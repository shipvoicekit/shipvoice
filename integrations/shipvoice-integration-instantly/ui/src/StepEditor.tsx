import {
  Button,
  Field,
  FieldGroup,
  FieldLabel,
  Input,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
  Textarea,
} from "@shipvoice/sdk-ui/kit";
import { type InstantlyStep } from "./pro.js";
import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";
/**
 * One email of a sequence, written in place (the founder, 2026-12-16): its
 * wait after the step before, and its email in one or more versions, two or
 * more making an A/B test. Used by the campaign sheet and by New email
 * campaign (phase 139), so writing an email looks the same in both.
 */

const VERSION = "ABCDE";

export function StepEditor({
  step,
  index,
  onChange,
  onRemove,
}: {
  step: InstantlyStep;
  index: number;
  onChange: (next: InstantlyStep) => void;
  onRemove: (() => void) | null;
}): React.JSX.Element {
  const [shown, setShown] = useState("0");
  const at = Math.min(Number(shown), step.variants.length - 1);

  function variant(i: number, part: "subject" | "body", value: string): void {
    onChange({
      ...step,
      variants: step.variants.map((v, j) =>
        j === i ? { ...v, [part]: value } : v,
      ),
    });
  }

  return (
    <section aria-label={`Step ${index + 1}`} className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <h4 className="text-[14px] font-semibold">Step {index + 1}</h4>
        {index > 0 && (
          <Field orientation="horizontal" className="w-auto gap-2">
            <Input
              id={`wait-${index}`}
              type="number"
              min={1}
              max={60}
              className="h-8 w-16 tabular-nums"
              value={step.wait_days}
              onChange={(e) =>
                onChange({
                  ...step,
                  wait_days: Math.max(1, Number(e.target.value)),
                })
              }
            />
            <FieldLabel
              htmlFor={`wait-${index}`}
              className="font-normal text-muted-foreground"
            >
              days after step {index}
            </FieldLabel>
          </Field>
        )}
        {onRemove && (
          <Button
            variant="ghost"
            size="icon-sm"
            className="ml-auto"
            aria-label={`Remove step ${index + 1}`}
            onClick={onRemove}
          >
            <Trash2 aria-hidden="true" />
          </Button>
        )}
      </div>
      <Tabs value={String(at)} onValueChange={setShown}>
        <div className="flex flex-wrap items-center gap-2">
          <TabsList>
            {step.variants.map((_, i) => (
              <TabsTrigger key={i} value={String(i)}>
                Version {VERSION[i]}
              </TabsTrigger>
            ))}
          </TabsList>
          {step.variants.length < VERSION.length && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                onChange({
                  ...step,
                  variants: [
                    ...step.variants,
                    { subject: step.variants[0]?.subject ?? "", body: "" },
                  ],
                });
                setShown(String(step.variants.length));
              }}
            >
              <Plus data-icon="inline-start" aria-hidden="true" />
              Version
            </Button>
          )}
          {step.variants.length > 1 && (
            <Button
              variant="ghost"
              size="sm"
              className="ml-auto"
              onClick={() => {
                onChange({
                  ...step,
                  variants: step.variants.filter((_, j) => j !== at),
                });
                setShown("0");
              }}
            >
              Remove version {VERSION[at]}
            </Button>
          )}
        </div>
        {step.variants.map((v, i) => (
          <TabsContent key={i} value={String(i)}>
            <FieldGroup className="gap-2">
              <Field>
                <Input
                  aria-label={`Step ${index + 1} subject, version ${VERSION[i]}`}
                  value={v.subject}
                  onChange={(e) => variant(i, "subject", e.target.value)}
                  placeholder={
                    index === 0
                      ? "Subject"
                      : "Subject (empty replies in the same thread)"
                  }
                />
              </Field>
              <Field>
                <Textarea
                  aria-label={`Step ${index + 1} email, version ${VERSION[i]}`}
                  rows={12}
                  value={v.body}
                  onChange={(e) => variant(i, "body", e.target.value)}
                  placeholder={"Hi {{firstName}},\n\n"}
                />
              </Field>
            </FieldGroup>
          </TabsContent>
        ))}
      </Tabs>
    </section>
  );
}
