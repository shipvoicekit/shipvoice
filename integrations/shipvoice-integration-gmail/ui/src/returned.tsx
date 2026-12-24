/** How the Google sign-in the person just came back from went. */
import { useHostActions } from "@shipvoice/sdk-ui";
import { Alert, AlertDescription } from "@shipvoice/sdk-ui/kit";

export function Returned() {
  const signIn = useHostActions().teamMailboxes?.returned;
  if (!signIn) return null;
  if (signIn.result === "done") {
    return (
      <Alert>
        <AlertDescription>
          The mailbox is connected. The first read takes the last 30 days.
        </AlertDescription>
      </Alert>
    );
  }
  return (
    <Alert variant="destructive">
      <AlertDescription>
        {signIn.result === "declined"
          ? "Google sign-in was cancelled. Nothing was connected."
          : (signIn.why ?? "Google did not accept the sign-in. Try again.")}
      </AlertDescription>
    </Alert>
  );
}
