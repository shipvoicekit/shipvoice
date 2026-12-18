import { render, screen } from "@testing-library/react";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle } from "../src/kit";

test("the kit draws the console's own components", () => {
  render(
    <Card>
      <CardHeader>
        <CardTitle>Pipelines</CardTitle>
      </CardHeader>
      <CardContent>
        <Badge>Connected</Badge>
        <Button>Sync now</Button>
      </CardContent>
    </Card>,
  );
  expect(screen.getByRole("button", { name: "Sync now" })).toBeTruthy();
  expect(screen.getByText("Pipelines")).toBeTruthy();
  expect(screen.getByText("Connected")).toBeTruthy();
});
