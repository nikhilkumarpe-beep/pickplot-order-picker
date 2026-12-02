const { test, expect } = require('@playwright/test');

test('route a warehouse scenario and clear the result', async ({ page }) => {
    await page.goto('http://127.0.0.1:8080');
    const input = page.getByLabel('JSON Grid Definition');
    await input.fill('{"grid":[[0,1,0],[0,0,0]],"start":[0,0],"target":[0,2]}');
    await page.getByRole('button', { name: 'Find Optimal Route' }).click();

    await expect(page.locator('#steps-val')).toHaveText('4');
    await expect(page.locator('#grid-container .path')).toHaveCount(3);
    const output = JSON.parse(await page.getByLabel('Calculation Output').inputValue());
    expect(output.path).toEqual([[0, 0], [1, 0], [1, 1], [1, 2], [0, 2]]);

    await page.getByRole('button', { name: 'Clear Grid' }).click();
    await expect(page.getByLabel('Calculation Output')).toHaveValue('');
    await expect(page.locator('#grid-container .grid-cell')).toHaveCount(0);
});

for (const { name, reducedMotion, columns } of [
    { name: 'a long route', reducedMotion: 'no-preference', columns: 80 },
    { name: 'a short route with reduced motion', reducedMotion: 'reduce', columns: 3 },
]) {
    test(`highlight ${name} without animation`, async ({ page }) => {
        await page.emulateMedia({ reducedMotion });
        await page.goto('http://127.0.0.1:8080');
        await page.getByLabel('JSON Grid Definition').fill(JSON.stringify({
            grid: [Array(columns).fill(0)],
            start: [0, 0],
            target: [0, columns - 1],
        }));
        await page.getByRole('button', { name: 'Find Optimal Route' }).click();

        const highlights = page.locator('#grid-container .path-static');
        await expect(highlights).toHaveCount(columns - 2);
        await expect(highlights.first()).toBeVisible();
        await expect(highlights.first()).toHaveCSS('animation-name', 'none');
        const pathColor = await page.locator('.legend .color-box.path').evaluate(
            swatch => getComputedStyle(swatch).backgroundImage
        );
        expect(pathColor).toContain('linear-gradient');
        await expect(highlights.first()).toHaveCSS('background-image', pathColor);
    });
}
