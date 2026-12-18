import { cn } from "cn";

/** A placeholder in the shape of what is on its way. Mark the loading region with aria-busy. */
function Skeleton({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="skeleton"
      aria-hidden="true"
      className={cn("animate-pulse rounded-md bg-muted", className)}
      {...props}
    />
  );
}

/** Lines of text on their way; the last runs 60% wide. */
function SkeletonText({
  lines = 3,
  lineClassName = "h-3.5",
  className,
}: {
  lines?: number;
  lineClassName?: string;
  className?: string;
}) {
  return (
    <div aria-hidden="true" className={cn("flex w-full flex-col gap-2.5", className)}>
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton
          key={i}
          className={cn(lineClassName, i === lines - 1 && lines > 1 ? "w-3/5" : "w-full")}
        />
      ))}
    </div>
  );
}

export { Skeleton, SkeletonText };
