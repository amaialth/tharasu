import { ChevronDown } from "lucide-react";

interface HelpItem {
  question: string;
  answer: string;
}

interface Props {
  title?: string;
  items: HelpItem[];
}

/** Questions and answers at the foot of a page. Native <details>, so it works from the keyboard and with find-in-page. */
export function HelpSection({ title = "Help", items }: Props) {
  return (
    <section className="border-t pt-4">
      <h2 className="mb-1 font-semibold">{title}</h2>
      <div className="divide-y">
        {items.map((item) => (
          <details key={item.question} className="group">
            <summary className="flex cursor-pointer list-none items-center justify-between gap-4 py-2.5 hover:text-primary [&::-webkit-details-marker]:hidden">
              {item.question}
              <ChevronDown className="size-4 shrink-0 text-muted-foreground transition-transform duration-300 ease-out-expo group-open:rotate-180" />
            </summary>
            <div className="unfold max-w-[72ch] pb-4 leading-relaxed whitespace-pre-line text-muted-foreground">{item.answer}</div>
          </details>
        ))}
      </div>
    </section>
  );
}
