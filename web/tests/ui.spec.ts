import { expect, test } from '@playwright/test';

const VIEWPORTS = [
  { name: 'android-390x844', width: 390, height: 844 },
  { name: 'desktop-1440x900', width: 1440, height: 900 },
] as const;

for (const vp of VIEWPORTS) {
  test.describe(`UI verification (${vp.name})`, () => {
    test.use({ viewport: { width: vp.width, height: vp.height } });

    test('renders all 3 screens, zero console/404 errors, no overflow, tabular-nums, touch targets >= 44px', async ({
      page,
    }) => {
      const consoleErrors: string[] = [];
      const pageErrors: string[] = [];
      const failedResponses: string[] = [];

      page.on('console', (msg) => {
        if (msg.type() === 'error') consoleErrors.push(msg.text());
      });
      page.on('pageerror', (err) => pageErrors.push(err.message));
      page.on('response', (resp) => {
        if (resp.status() >= 400) failedResponses.push(`${resp.status()} ${resp.url()}`);
      });

      // 1. Home: Match List (#/)
      await page.goto('./');
      await expect(page.getByTestId('match-list')).toBeVisible();
      const rowCount = await page.getByTestId('match-row').count();
      expect(rowCount).toBeGreaterThan(10);

      // Verify no horizontal overflow
      const overflowHome = await page.evaluate(
        () => document.documentElement.scrollWidth > window.innerWidth + 1,
      );
      expect(overflowHome).toBe(false);

      // Verify mobile touch targets >= 44px on nav & filter buttons
      const smallControls = await page.evaluate(() => {
        const els = Array.from(document.querySelectorAll('header a, section button, input, select'));
        return els
          .map((el) => ({ text: (el.textContent || '').trim(), h: el.getBoundingClientRect().height }))
          .filter((x) => x.h > 0 && x.h < 43.5);
      });
      expect(smallControls).toEqual([]);

      // Verify tabular-nums & zero card shadows / gradients
      const styleAudit = await page.evaluate(() => {
        const tabularEl = document.querySelector('.tabular-nums');
        const fontVar = tabularEl ? getComputedStyle(tabularEl).fontVariantNumeric : '';
        const listEl = document.querySelector('[data-testid="match-list"]');
        const boxShadow = listEl ? getComputedStyle(listEl).boxShadow : '';
        const bgImg = listEl ? getComputedStyle(listEl).backgroundImage : '';
        return { fontVar, boxShadow, bgImg };
      });
      expect(styleAudit.fontVar).toContain('tabular-nums');
      expect(styleAudit.boxShadow).toBe('none');
      expect(styleAudit.bgImg).toBe('none');

      await page.screenshot({ path: `test-results/${vp.name}-home.png`, fullPage: false });

      // 2. Navigate to a READY match detail (#/mac/:id)
      const readyRow = page.locator('[data-testid="match-row"][data-status="READY"]').first();
      await expect(readyRow).toBeVisible();
      await readyRow.click();
      await expect(page).toHaveURL(/#\/mac\/iddaa_\d+/);
      await expect(page.getByText('Son 5 resmi maç analizi')).toBeVisible();

      const overflowDetail = await page.evaluate(
        () => document.documentElement.scrollWidth > window.innerWidth + 1,
      );
      expect(overflowDetail).toBe(false);

      // Reload on HashRouter detail route -> must NOT 404
      await page.reload();
      await expect(page.getByText('Son 5 resmi maç analizi')).toBeVisible();

      await page.screenshot({ path: `test-results/${vp.name}-detail.png`, fullPage: false });

      // 3. Navigate to Kasa & Kuponlar (#/kuponlar)
      await page.getByRole('link', { name: /Kasa & Kuponlar/i }).click();
      await expect(page).toHaveURL(/#\/kuponlar/);
      await expect(page.getByTestId('bankroll-equity')).toContainText('TL');
      const couponCards = await page.getByTestId('coupon-card').count();
      expect(couponCards).toBe(5);
      const overflowCoupons = await page.evaluate(
        () => document.documentElement.scrollWidth > window.innerWidth + 1,
      );
      expect(overflowCoupons).toBe(false);
      await page.screenshot({ path: `test-results/${vp.name}-coupons.png`, fullPage: false });

      // 4. Navigate to Accuracy Log (#/dogruluk)
      await page.getByRole('link', { name: /Doğruluk/i }).click();
      await expect(page).toHaveURL(/#\/dogruluk/);
      await expect(page.getByRole('heading', { name: /Doğruluk kaydı/i })).toBeVisible();

      const overflowAcc = await page.evaluate(
        () => document.documentElement.scrollWidth > window.innerWidth + 1,
      );
      expect(overflowAcc).toBe(false);

      await page.screenshot({ path: `test-results/${vp.name}-accuracy.png`, fullPage: false });

      expect(consoleErrors).toEqual([]);
      expect(pageErrors).toEqual([]);
      expect(failedResponses).toEqual([]);
    });

    test('renders failure warning banner when status.json is failed while keeping matches visible', async ({
      page,
    }) => {
      await page.route('**/data/status.json', async (route) => {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            last_attempt_at: '2026-12-24T15:00:00Z',
            status: 'failed',
            reason: 'Gate 2: Kasıtlı bozuk veri testi',
            last_valid_snapshot_at: '2026-12-24T14:30:00Z',
          }),
        });
      });

      await page.goto('./');
      const banner = page.getByTestId('status-warning-banner');
      await expect(banner).toBeVisible();
      await expect(banner).toContainText('Güncelleme başarısız');
      await expect(banner).toContainText('Gate 2: Kasıtlı bozuk veri testi');
      await expect(page.getByTestId('match-list')).toBeVisible();
    });
  });
}
