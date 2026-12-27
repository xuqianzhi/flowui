import { LandingView } from "../landing/LandingView";
import { EXAMPLES } from "../landing/media";
import { Logo } from "../pages/Logo";
import { guides, homeTitle } from "./links";

export const home = {
  title: homeTitle,
  description: "Turn one video format into a series. Write scripts, create reference images, plan scenes and generate AI video clips in a reusable FlowUI workflow.",
};
export const legal = {
  privacy: ["Privacy Policy | FlowUI", "How FlowUI handles accounts, project files, payments and cookie choices, and how to exercise your privacy rights."],
  terms: ["Terms of Service | FlowUI", "Read the terms for creating videos with FlowUI, including account access, acceptable use, credits and subscriptions."],
  refunds: ["Refund Policy | FlowUI", "Find out how FlowUI handles subscription and credit purchases, cancellations and refund requests."],
};

interface Guide {
  title: string;
  heading: string;
  description: string;
  example: number;
  scenario: string;
  steps: [string, string][];
  answers: [string, string][];
}

const content: Record<typeof guides[number]["slug"], Guide> = {
  "ai-video-workflow": {
    title: "Build a Reusable AI Video Workflow | FlowUI",
    heading: "Make a series from one video workflow",
    description: "Plan a repeatable series in FlowUI. Turn a brief into a script, reusable visual references, a storyboard and individual video clips.",
    example: 2,
    scenario: "For a series about everyday inventions, give each episode the same three beats. Show a familiar frustration, reveal how the object works, then show the difference it makes. This example follows a self-heating mug.",
    steps: [
      ["Save the format", "Create a collection for the series. In its instructions, describe the audience, tone and recurring shots. Keep the specific invention in each project’s brief."],
      ["Make the handoff visible", "Write a script for the mug episode. Give the mug a reference image and use its ID in each scene where it should appear. Check that the color, handle and setting match."],
      ["Review before you render", "Read the storyboard in order. If a cut jumps from breakfast to an empty office, revise the transition here. Generate the clips after each scene describes the intended action."],
    ],
    answers: [
      ["How do I make the next episode?", "Open a new project in the same collection and change the brief. It inherits the active workflow and shared collection instructions."],
      ["Can I change the steps?", "Yes. Copy the workflow before experimenting if you want to keep the original. Editing the active workflow affects other projects in the collection."],
    ],
  },
  "ai-product-video-generator": {
    title: "AI Product Video Generator for Short Ads | FlowUI",
    heading: "Show a product benefit in four shots",
    description: "Build an AI product video around a real use case. See a water bottle ad go from a visual hook to a final product shot, then try the workflow.",
    example: 0,
    scenario: "A bottle on a table tells you very little about insulation. In this example the viewer first sees the heat, then the cold drink. The final shot gives the product room to be recognized.",
    steps: [
      ["Start with a situation", "Describe a hot afternoon and a thirsty traveler. Pick one benefit you can substantiate. Leave out precise performance claims you haven’t verified."],
      ["Keep the product recognizable", "Upload a clear product image you have permission to use. Check the cap, silhouette and label in the cold reveal, first sip and final pack shot."],
      ["Compare the cuts", "Review the four clips together. If the bottle changes hands at the cut, adjust the affected scene and regenerate just that clip. Check any generated text before publishing."],
    ],
    answers: [
      ["Can I use my own product photos?", "Yes. Add your photos as collection assets for reuse across projects, or upload a reference to an individual project."],
      ["Can I reuse the ad for another product?", "Reuse the sequence of shots. Replace the product references and write a demonstration that fits the new benefit."],
    ],
  },
  "batch-ai-video-generator": {
    title: "Batch AI Video Generation for Multiple Scenes | FlowUI",
    heading: "Generate a set of clips in one step",
    description: "Use a storyboard to draft multiple AI video prompts in order. Review the batch, render selected scenes and retry individual shots in FlowUI.",
    example: 1,
    scenario: "A sneaker campaign needs three distinct angles. Start close on the first step, follow the shoes out onto the street and finish with a wider shot of the runner. Give each shot its own result so you can replace it independently.",
    steps: [
      ["Set the count", "Number the scenes in the storyboard. In Video generation, set the result count to three for this sequence. Each result becomes a separate node."],
      ["Check the batch", "Draft the prompts together. Check shoe color, travel direction and framing across the three results. Keep dialogue and action specific to each shot."],
      ["Choose what to render", "Generate an individual clip to check the look, or start the clips together. Review credit estimates first. Download the outputs and arrange them in your editor."],
    ],
    answers: [
      ["How many clips can a step hold?", "A step supports up to 20 results. Your plan, available credits and generation limits still apply."],
      ["Does a batch produce one finished movie?", "It produces separate clips. You control the final order, cuts and soundtrack in your video editor."],
    ],
  },
};
export const pages = guides.map(link => ({ ...link, ...content[link.slug] }));

export function Home() {
  return <LandingView prices={null} onEnter={() => {}} onShowcase={() => {}} />;
}

export function GuidePage({ page }: { page: typeof pages[number] }) {
  const example = EXAMPLES[page.example]!;
  return (
    <div className="guide">
      <header><a href="/"><Logo /></a><a className="guide-cta" href="/#/signup">Start free</a></header>
      <main>
        <nav aria-label="Breadcrumb"><a href="/">FlowUI</a> / {page.label}</nav>
        <section className="guide-intro">
          <div>
            <h1>{page.heading}</h1>
            <p>{page.scenario}</p>
            <a className="guide-cta" href="/#/showcase">Explore the demo →</a>
          </div>
          <figure>
            <video src={example.video.src} poster={example.video.poster} aria-label={example.video.label}
              controls playsInline muted preload="none" />
            <figcaption>{example.scenes.join(" · ")}</figcaption>
          </figure>
        </section>
        <section>
          <h2>Try the workflow</h2>
          <ol>{page.steps.map(([name, text], i) => (
            <li key={name}><img src={example.images[i]} alt={example.scenes[i]} width="320" height="200" loading="lazy" />
              <h3>{i + 1}. {name}</h3><p>{text}</p></li>
          ))}</ol>
        </section>
        <section><h2>Common questions</h2>
          {page.answers.map(([q, a]) => <details key={q}><summary>{q}</summary><p>{a}</p></details>)}
        </section>
        <nav aria-label="Related guides">{guides.filter(g => g.slug !== page.slug).map(g =>
          <a key={g.slug} href={`/${g.slug}`}>{g.label} →</a>)}</nav>
      </main>
      <footer><a href="/">FlowUI</a><a href="/privacy">Privacy</a><a href="/terms">Terms</a>
        <a href="/#/cookies">Cookie settings</a></footer>
    </div>
  );
}
