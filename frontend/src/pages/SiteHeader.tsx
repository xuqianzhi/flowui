// The header of the landing page, the sign-in page and the dashboard: the
// app's name, leading home, and what the page offers on the right.
import type { ReactNode } from "react";
import { Wordmark } from "./Wordmark";

export function SiteHeader({
  home,
  onHome,
  children,
}: {
  /** Where the name leads. */
  home: string;
  /** Also done on a click of the name. */
  onHome?: () => void;
  children?: ReactNode;
}) {
  return (
    <header className="site-header">
      <a className="site-header__brand has-wordmark" href={home} onClick={onHome}>
        <Wordmark />
      </a>
      {children && <nav className="site-header__nav">{children}</nav>}
    </header>
  );
}
