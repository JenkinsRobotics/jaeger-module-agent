import { expect, test } from '@playwright/test';

test('Outputs shows the hardware panel and sound, and a virtual display can be added and removed', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Robot section' }).click();
  await page.getByRole('button', { name: 'Outputs', exact: true }).click();
  await expect(page.getByText('Speaker', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Add display' }).click();
  await expect(page.getByLabel('Display name')).toHaveValue('Display 1');
  await page.reload();
  await expect(page.getByLabel('Display name')).toHaveValue('Display 1');
  await page.getByRole('button', { name: 'Remove' }).click();
  await expect(page.getByLabel('Display name')).toHaveCount(0);
});
