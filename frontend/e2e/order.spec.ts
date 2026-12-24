import { expect, test, type Page } from "@playwright/test";

/** Wait until Genie finishes a reply (the composer's Send button is usable again once typed into). */
async function say(page: Page, text: string) {
  const box = page.getByLabel("Message");
  await box.fill(text);
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText("Thinking…")).toHaveCount(0);
}

test("preview, edit and confirm an order through Genie", async ({ page }) => {
  // Sign up a fresh user through the UI (veg, no allergies, Bengaluru).
  await page.goto("/");
  await expect(page).toHaveURL(/\/login$/);
  await page.getByRole("button", { name: /Create an account/ }).click();
  await page.getByLabel("Email").fill(`e2e-${Date.now()}@example.com`);
  await page.getByLabel("Password").fill("e2e-password-123");
  await page.getByLabel("Delivery address").fill("MG Road, Bengaluru");
  await page.getByLabel(/Usual budget/).fill("2000");
  await page.getByRole("button", { name: "Sign up" }).click();
  await expect(page).toHaveURL("http://localhost:3000/");

  const panel = page.getByTestId("cart-panel");

  // 1. Preview: Genie adds the dish and pauses on a preview with Confirm / No buttons.
  await say(page, "Order one Jeera Rice (Special) from Dosa Junction 97");
  await expect(panel.getByTestId("cart-item")).toHaveCount(1);
  await expect(panel.getByTestId("cart-item")).toContainText("1× Jeera Rice (Special)");
  await expect(panel.getByTestId("preview")).toContainText("₹286");
  await expect(panel.getByRole("button", { name: "Confirm" })).toBeVisible();

  // The tool trace lists what ran.
  await page.getByRole("button", { name: /tool calls?/ }).last().click();
  await expect(page.getByTestId("tool-row").filter({ hasText: "preview_order" })).toHaveCount(1);

  // 2. Edit: change the quantity by typing; the cart and a fresh preview follow.
  await say(page, "Actually make it two");
  await expect(panel.getByTestId("cart-item")).toContainText("2× Jeera Rice (Special)");
  await expect(panel.getByTestId("preview")).toContainText("₹572");

  // 3. Confirm with the button (a structured action carrying the confirmation id).
  await panel.getByRole("button", { name: "Confirm" }).click();
  await expect(panel.getByTestId("placed")).toBeVisible();
  await expect(panel.getByRole("button", { name: "Confirm" })).toHaveCount(0);
});
