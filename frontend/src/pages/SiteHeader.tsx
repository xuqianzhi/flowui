// The header of the landing page, the sign-in page and the dashboard: the
// app's logo, leading home, and what the page offers on the right.
import type { ReactNode } from "react";
import { Logo } from "./Logo";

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
      <a className="site-header__brand" href={home} onClick={onHome}>
        <Logo />
      </a>
      {children && <nav className="site-header__nav">{children}</nav>}
    </header>
  );
}
