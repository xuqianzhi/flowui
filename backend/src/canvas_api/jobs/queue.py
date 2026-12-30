"""Queue a node's generation: plan it from its inputs, record the job, and
hand it to the worker. Used by the generate route and by workflow runs."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..billing.plans import Plan as BillingPlan
from ..contract import ErrorCode, ImageQuote, Job, MediaKind, Node, Operation, Output
from ..domain.planner import Plan, Reference, plan
from ..domain.workflow import step_by_key
from ..errors import ApiError
from ..spending import item
from ..store import Store
from ..store.billing import Item
from .context import StepContext

if TYPE_CHECKING:
    from ..spending import Spending
    from .worker import Worker


def input_video_seconds(outputs: list[Output]) -> float:
    """How much video goes in: it is billed by its length too."""
    return sum(
        (o.asset.duration_s or 0)
        for o in outputs
        if o.kind == MediaKind.video and o.asset is not None
    )


def plan_generation(
    store: Store,
    worker: Worker,
    node: Node,
    admin: bool,
    allowed: frozenset[str] | None = None,
    quote: ImageQuote | None = None,
    owner_plan: BillingPlan | None = None,
) -> tuple[Plan, Item]:
    """What generating `node` would run and cost (409 / 422 if it can't).
    `allowed`: the models of the payer's plan, which pick its default."""
    inputs = store.node_inputs(node)
    if node.kind == MediaKind.text and node.workflow_step:
        project = store.get_project(node.project_id)
        step = step_by_key(project.workflow, node.workflow_step)
        if step and step.kind == MediaKind.text:
            model = worker.catalog.get(node.kind, node.params.model, allowed)
            context, nodes, position = StepContext.for_node(store, project, step, node.id)
            job, _ = context.text_input(
                name=node.name,
                position=position,
                total=len(nodes),
                prompt=node.prompt,
                model=model.id,
                inputs=inputs,
            )
            planned = Plan(worker.catalog.provider(model), Operation.text_generate, job)
            return planned, item(model, job.params)
    refs = [Reference(node=n, output=o) for n, o in inputs]
    planned = plan(node, refs, worker.catalog, admin, allowed)
    params = planned.job_input.params
    video_input_s = input_video_seconds([r.output for r in refs])
    model = worker.catalog.get(node.kind, params.model)
    cost = item(
        model,
        params,
        video_input_s,
        input_images=sum(r.kind == MediaKind.image for r in planned.job_input.refs),
    )
    if allowed is None or model.id in allowed:
        if model.requires_quote and quote is None:
            raise ApiError(
                409,
                ErrorCode.validation_error,
                "Refresh FlowUI to see this model's price before generating.",
                {"reason": "refresh_catalog", "node_id": node.id},
            )
        price = owner_plan.price(cost.credits) if owner_plan else cost.credits
        if quote and (quote.model != model.id or price > quote.credits):
            raise ApiError(
                409,
                ErrorCode.validation_error,
                "The model or price changed. Check the updated cost before generating again.",
                {"reason": "quote_changed", "node_id": node.id, "credits": str(price)},
            )
    return planned, cost


def start_job(store: Store, worker: Worker, node: Node, planned: Plan, charge: str) -> Job:
    """Record a planned, paid-for generation and hand it to the worker."""
    try:
        job = store.create_job(
            node, planned.provider, planned.operation, planned.job_input, charge
        )
    except BaseException:
        if charge:  # nothing will run: give it back
            store.refund_charge(charge)
        raise
    # Images and videos wait a moment, so they can still be canceled.
    worker.enqueue(job.id, hold=job.operation != Operation.text_generate)
    return job


def queue_generation(
    store: Store,
    worker: Worker,
    node: Node,
    actor: str,
    spending: Spending,
    admin: bool,
    quote: ImageQuote | None = None,
) -> Job:
    """Generate `node` for `actor`, charged once it is known to be valid."""
    collection_id = store.collection_of(node.project_id)
    owner_plan = spending.plan_of(collection_id)
    planned, cost = plan_generation(
        store, worker, node, admin, spending.models_of(owner_plan), quote, owner_plan
    )
    spending.check_jobs(collection_id, 1)
    (charge,) = spending.charge(actor, collection_id, [cost], owner_plan)
    return start_job(store, worker, node, planned, charge)
