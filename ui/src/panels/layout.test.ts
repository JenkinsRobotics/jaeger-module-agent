import { expect, test } from "vitest";
import { moved, ordered } from "./layout";

test("a saved order is kept, and a panel it never knew comes after", () => {
  expect(ordered(["chat", "avatar", "activity"], ["avatar", "gone", "chat"])).toEqual(["avatar", "chat", "activity"]);
});
test("a panel moves one place, steps over hidden ones, and stops at the ends", () => {
  expect(moved(["chat", "avatar", "activity"], "avatar", -1)).toEqual(["avatar", "chat", "activity"]);
  expect(moved(["chat", "avatar", "activity"], "chat", -1)).toEqual(["chat", "avatar", "activity"]);
  expect(moved(["chat", "workspace", "avatar"], "avatar", -1, ["chat", "avatar"])).toEqual(["avatar", "workspace", "chat"]);
});
