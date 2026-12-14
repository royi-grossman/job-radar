import { expect, test } from "vitest";
import { modelName } from "@/components/insights";

test("a model id reads as a name with its version", () => {
  expect(modelName("claude-opus-5-5")).toBe("Claude Opus 5.5");
  expect(modelName("claude-sonnet-5")).toBe("Claude Sonnet 5");
});

test("an id of another shape shows as it is", () => {
  expect(modelName("test-model")).toBe("test-model");
  expect(modelName("claude-3-5-sonnet-20241022")).toBe("claude-3-5-sonnet-20241022");
});
