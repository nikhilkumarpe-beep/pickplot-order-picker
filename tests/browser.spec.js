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

test('compare detours without changing the original scenario', async ({ page }) => {
    await page.goto('http://127.0.0.1:8080');
    const input = page.getByLabel('JSON Grid Definition');
    const scenario = '{"grid":[[0,0,0],[0,0,0]],"start":[0,0],"target":[0,2]}';
    await input.fill(scenario);
    await page.getByRole('button', { name: 'Find Optimal Route' }).click();
    const closure = page.getByLabel('Close one cell on the original route');
    await closure.selectOption('1');
    await expect(page.locator('#disruption-result')).toContainText('4 steps · 2 extra');
    await expect(page.locator('#cell-0-1')).toHaveClass(/closed-cell/);
    await expect(page.locator('#grid-container .path')).toHaveCount(3);
    await expect(input).toHaveValue(scenario);

    await closure.selectOption('');
    await expect(page.locator('.closed-cell')).toHaveCount(0);
    await expect(page.locator('#cell-0-1')).toHaveClass(/path/);

    await input.fill('{"grid":[[0,0,0]],"start":[0,0],"target":[0,2]}');
    await expect(closure).toBeHidden();
    await page.getByRole('button', { name: 'Find Optimal Route' }).click();
    await closure.selectOption('1');
    await expect(page.locator('#disruption-result')).toContainText('Target unreachable');
    await expect(page.locator('#grid-container .path')).toHaveCount(0);
});
