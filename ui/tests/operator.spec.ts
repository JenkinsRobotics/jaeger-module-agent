import { test, expect } from "@playwright/test";

test("default Jaeger avatar renders and saves its view and accent", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", e => errors.push(e.message));
  await page.goto("/");
  const panel = page.getByRole("region", { name: "Avatar view" });
  const canvas = panel.frameLocator('iframe[title="Avatar renderer"]').locator("#out");
  await expect.poll(async () => canvas.evaluate((c: HTMLCanvasElement) => {
    const pixels = c.getContext("2d")!.getImageData(0,0,c.width,c.height).data;
    return pixels.some((n, i) => i % 4 !== 3 && n > 100);
  })).toBe(true);
  await page.getByLabel("Configure avatar", { exact: true }).click();
  await expect(page.getByLabel("Avatar representation", { exact: true })).toHaveValue("mascot_2d");
  await page.getByLabel("Avatar representation", { exact: true }).selectOption("mascot_3d");
  await page.getByLabel("Avatar accent color", { exact: true }).fill("#ff589c");
  await page.getByRole("button", { name: "Apply avatar", exact: true }).click();
  await page.reload();
  await page.getByLabel("Configure avatar", { exact: true }).click();
  await expect(page.getByLabel("Avatar accent color", { exact: true })).toHaveValue("#ff589c");
  await page.getByLabel("Avatar representation", { exact: true }).selectOption("mascot_led");
  await page.getByLabel("Avatar output resolution", { exact: true }).selectOption("64x64");
  await page.getByRole("button", { name: "Apply avatar", exact: true }).click();
  await expect(async () => {
    expect(await canvas.evaluate((c: HTMLCanvasElement) => [c.width,c.height])).toEqual([64,64]);
  }).toPass({timeout:10000});
  expect(errors).toEqual([]);
});

test("operator pages use the real API and preserve edits", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Conversation", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Models", exact: true }).click();
  await expect(page.getByLabel("Provider", { exact: true })).toBeVisible();
  await page.getByLabel("Provider", { exact: true }).selectOption("openai");
  await page.getByLabel("Model ID", { exact: true }).fill("operator-ui-test");
  await page
    .getByLabel("Provider endpoint", { exact: true })
    .fill("http://127.0.0.1:9/v1");
  await page.getByRole("button", { name: "Save & apply", exact: true }).click();
  await expect(
    page.getByText(
      "Settings saved. The agent is starting with this configuration.",
    ),
  ).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "Models", exact: true }).click();
  await expect(page.getByLabel("Model ID", { exact: true })).toHaveValue(
    "operator-ui-test",
  );
  await page.getByRole("button", { name: "Memory", exact: true }).click();
  await page.getByLabel("Key", { exact: true }).fill("preferred_name");
  await page.getByLabel("Value", { exact: true }).fill("Mochi");
  await page.getByRole("button", { name: "Save fact", exact: true }).click();
  await expect(
    page.getByRole("status").filter({ hasText: "Fact saved." }),
  ).toBeVisible();
  await expect(
    page.locator(".list-row").filter({ hasText: "preferred_name" }),
  ).toContainText("Mochi");
  await page.getByRole("button", { name: "Skills", exact: true }).click();
  await page.getByLabel("Skill name", { exact: true }).fill("operator-test");
  await page
    .getByLabel("Instructions (Markdown)", { exact: true })
    .fill(
      "---\nname: operator-test\ndescription: A local test skill.\n---\nRead the current time when asked.",
    );
  await page.getByRole("button", { name: "Save skill", exact: true }).click();
  await expect(
    page.locator(".list-row").filter({ hasText: "operator-test" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Appearance", exact: true }).click();
  await page
    .getByRole("button", { name: "Jaeger shield", exact: true })
    .click();
  await page.getByLabel("Menu icon", { exact: true }).selectOption("pillbot");
  await page
    .getByRole("button", { name: "Save appearance", exact: true })
    .click();
  await expect(
    page.getByRole("status").filter({ hasText: "Appearance saved." }),
  ).toBeVisible();
  await page.reload();
  await expect(
    page.getByRole("button", { name: "Jaeger shield", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByLabel("Menu icon", { exact: true })).toHaveValue(
    "pillbot",
  );
  await expect(
    page
      .frameLocator("iframe")
      .getByRole("button", { name: "Stop agent work", exact: true }),
  ).toBeVisible();
  for (const name of [
    "Tools",
    "Integrations",
    "Tasks & helpers",
    "Voice",
    "Settings",
    "This robot",
  ]) {
    await page.getByRole("button", { name, exact: true }).click();
    await expect(
      page.getByRole("heading", { name, exact: true }),
    ).toBeVisible();
  }
  await expect(
    page.getByRole("heading", { name: "Installed modules", exact: true }),
  ).toBeVisible();
  await page.screenshot({
    path: "/tmp/jaeger-agent-device-desktop.png",
    fullPage: true,
  });
  expect(errors).toEqual([]);
});

test("mobile navigation and forms remain usable", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("button", { name: "Models", exact: true }).click();
  await expect(page.getByLabel("Provider", { exact: true })).toBeVisible();
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth > innerWidth,
  );
  expect(overflow).toBe(false);
  await page.screenshot({
    path: "/tmp/jaeger-agent-models-mobile.png",
    fullPage: true,
  });
});

test("Rich TUI keeps its banner and commands and shares the primary session", async ({
  page,
  request,
}) => {
  await page.goto("/?surface=tui");
  await expect(page.getByText("Rich TUI", { exact: true })).toBeVisible();
  await expect(page.locator(".rich-banner")).toContainText("█████");
  await page
    .getByLabel("Rich TUI message", { exact: true })
    .fill("/help");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByRole("status")).toContainText(
    "/new — new conversation",
  );
  const state = await (await request.get("/api/state")).json();
  expect(state.session).toBe("robot");
  await page
    .getByLabel("Rich TUI message", { exact: true })
    .fill("/clear");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.locator(".rich-banner")).toBeVisible();
  await page.screenshot({
    path: "/tmp/jaeger-agent-rich-tui.png",
    fullPage: true,
  });
});

test('imported robot pages share the operator server and apply display settings', async ({ page, request }) => {
  await page.goto('/');
  await page.getByRole('button', {name: 'Avatar library', exact: true}).click();
  await expect(page.getByRole('heading', {name:'Avatar library',exact:true})).toHaveCount(2);
  await page.getByPlaceholder('Find a pack').fill('jaeger');
  await expect(page.getByRole('button', {name:'Play',exact:true}).first()).toBeVisible();
  await page.getByRole('button', {name:'Display settings',exact:true}).click();
  await page.getByLabel('Brightness', {exact:false}).fill('0.6');
  await page.getByLabel('Brightness', {exact:false}).press('Tab');
  await expect(page.getByRole('status').filter({hasText:'Applied'})).toBeVisible();
  expect((await (await request.get('/settings')).json()).settings.panel.brightness).toBe(.6);
  for (const name of ['Outputs', 'Assets', 'Editors', 'Perform', 'System']) {
    await page.getByRole('button', {name,exact:true}).click();
    await expect(page.locator('.robot-ui')).toBeVisible();
  }
});
