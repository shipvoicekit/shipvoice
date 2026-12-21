import { render, screen } from "@testing-library/react";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Item,
  ItemContent,
  ItemGroup,
  ItemTitle,
  Progress,
  Spinner,
  Textarea,
  ToggleGroup,
  ToggleGroupItem,
} from "../src/kit";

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

test("the kit has what a campaign page needs: progress, a spinner, items and a text field", () => {
  render(
    <ItemGroup>
      <Item>
        <ItemContent>
          <ItemTitle>Week one</ItemTitle>
        </ItemContent>
      </Item>
      <Progress value={40} aria-label="Sent" />
      <Spinner />
      <Textarea aria-label="Step" value="Hello" readOnly showCount countMax={160} />
      <ToggleGroup type="single" aria-label="Wait">
        <ToggleGroupItem value="1">1 day</ToggleGroupItem>
      </ToggleGroup>
    </ItemGroup>,
  );
  expect(screen.getByText("Week one")).toBeTruthy();
  expect(screen.getByRole("progressbar", { name: "Sent" })).toBeTruthy();
  expect(screen.getByRole("status")).toBeTruthy();
  expect(screen.getByText("5/160")).toBeTruthy();
  expect(screen.getByRole("radio", { name: "1 day" })).toBeTruthy();
});
