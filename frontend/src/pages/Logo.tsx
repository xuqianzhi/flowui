// The FlowUI logo. The dark one has light ink, and the browser loads only the
// file for the current theme.
import dark from "../assets/logo-dark.svg";
import light from "../assets/logo.svg";

export function Logo() {
  return (
    <picture>
      <source media="(prefers-color-scheme: dark)" srcSet={dark} />
      <img className="logo" src={light} alt="FlowUI" />
    </picture>
  );
}
