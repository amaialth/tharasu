import { type ReactNode } from "react";

/** The page area beside the sidebar. `checking` hides the page until its sign-in check has passed. */
export function MainContent({ children, checking }: { children: ReactNode; checking: boolean }) {
  return (
    <main className="min-w-0 pb-10" aria-busy={checking || undefined}>
      {!checking && <div className="page-in">{children}</div>}
      {!checking && (
        <p className="px-6 pt-8 text-xs text-muted-foreground">
          Ratings, signals and AI reports are the output of rules and models, for your own research. They are not investment advice.
        </p>
      )}
    </main>
  );
}
