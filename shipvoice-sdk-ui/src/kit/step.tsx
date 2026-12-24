import type { ReactNode } from "react";

import { FieldDescription, FieldLegend, FieldSet } from "./field.js";

/** One part of a form: a title, its fields, and a line under them. */
export function Step({
  title,
  hint,
  children,
}: {
  title: string;
  hint?: ReactNode;
  children: ReactNode;
}) {
  return (
    <FieldSet aria-label={title} className="min-w-0 gap-2">
      <FieldLegend
        variant="label"
        className="mb-2 text-[13px] font-medium data-[variant=label]:text-[13px]"
      >
        {title}
      </FieldLegend>
      {children}
      {hint && <FieldDescription className="text-[13px]">{hint}</FieldDescription>}
    </FieldSet>
  );
}
