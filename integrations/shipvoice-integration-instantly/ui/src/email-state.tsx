import { Chip, type ChipColor } from "./chip.js";
import type { ListedProspect } from "./pro.js";

const EMAIL_STATUS: Record<
  ListedProspect["email_status"],
  { label: string; color: ChipColor | null }
> = {
  verified: { label: "Verified", color: "success" },
  guessed: { label: "Guessed", color: "warning" },
  none: { label: "No email", color: null },
};

/** Whether a prospect's email is verified, guessed or missing. */
export function EmailState({ p }: { p: ListedProspect }) {
  const s = EMAIL_STATUS[p.email_status];
  if (!s.color)
    return <span className="text-[13px] text-muted-foreground">{s.label}</span>;
  return (
    <Chip variant="caption" color={s.color}>
      {s.label}
    </Chip>
  );
}
