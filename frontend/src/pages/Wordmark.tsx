// The app's name, as plain text whose letters hop in turn when what it sits
// in (a link or button, class "has-wordmark") is hovered.
export function Wordmark() {
  return (
    <span className="wordmark" role="img" aria-label="FlowUI">
      {[..."FlowUI"].map((letter, i) => (
        <span key={i} aria-hidden="true" style={{ animationDelay: `${i * 60}ms` }}>
          {letter}
        </span>
      ))}
    </span>
  );
}
