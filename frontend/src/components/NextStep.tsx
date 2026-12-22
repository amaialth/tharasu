import Link from "next/link";
import { type LucideIcon } from "lucide-react";
import { buttonVariants } from "@/components/ui/button";

interface Props {
  title: string;
  description: string;
  href: string;
  buttonText?: string;
  icon?: LucideIcon;
}

/** Where to go after this page. */
export function NextStep({ title, description, href, buttonText = "Go", icon: Icon }: Props) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-lg border bg-accent/50 px-4 py-3">
      {Icon && <Icon className="size-5 shrink-0 text-primary" aria-hidden />}
      <div className="min-w-0 flex-1 basis-60">
        <p className="font-semibold">{title}</p>
        <p className="text-sm text-muted-foreground">{description}</p>
      </div>
      <Link href={href} className={buttonVariants({ size: "sm" })}>{buttonText}</Link>
    </div>
  );
}
