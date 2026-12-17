// @vitest-environment jsdom
import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';

/**
 * Cascade checks for shell rules that plain component tests cannot see.
 *
 * The stylesheet is injected into jsdom so `display` is the value the browser
 * would compute, not just the presence of a class.
 */
const CSS_CANDIDATES = [
  resolve(process.cwd(), 'packages/web/src/styles/app.css'),
  resolve(process.cwd(), 'src/styles/app.css'),
];
const CSS = readFileSync(
  CSS_CANDIDATES.find((path) => existsSync(path)) ?? CSS_CANDIDATES[0],
  'utf8',
);

function mount(bp: string, extra = ''): HTMLElement {
  document.body.innerHTML = `
    <div class="distill-studio-root" data-bp="${bp}">
      <header class="ds-topbar">
        <button class="ds-icon-btn ds-hamburger" type="button"></button>
      </header>
      ${extra}
    </div>`;
  return document.body.firstElementChild as HTMLElement;
}

afterEach(() => {
  document.head.querySelectorAll('style[data-test="responsive"]').forEach((node) => node.remove());
  document.body.innerHTML = '';
});

function injectStyles(): void {
  const style = document.createElement('style');
  style.dataset.test = 'responsive';
  style.textContent = CSS;
  document.head.append(style);
}

describe('shell responsive cascade', () => {
  it('shows the hamburger only below 1024px', () => {
    injectStyles();

    for (const bp of ['xs', 'sm', 'md']) {
      mount(bp);
      const hamburger = document.querySelector<HTMLElement>('.ds-hamburger');
      expect(getComputedStyle(hamburger as HTMLElement).display, bp).toBe('inline-flex');
    }

    mount('lg');
    const hamburger = document.querySelector<HTMLElement>('.ds-hamburger');
    expect(getComputedStyle(hamburger as HTMLElement).display).toBe('none');
  });

  it('gives the hamburger a 44px touch target below 1024px', () => {
    injectStyles();
    mount('xs');
    const hamburger = document.querySelector<HTMLElement>('.ds-hamburger') as HTMLElement;
    expect(getComputedStyle(hamburger).width).toBe('44px');
    expect(getComputedStyle(hamburger).height).toBe('44px');
  });

  it('uses the modal drawer for navigation with readable labels', () => {
    injectStyles();
    document.body.innerHTML = `
      <div class="distill-studio-root" data-bp="xs">
        <div class="ds-drawer">
          <nav class="ds-sidenav">
            <a class="ds-nav-item"><span class="ds-nav-label">数据</span></a>
          </nav>
        </div>
      </div>`;
    const item = document.querySelector<HTMLElement>('.ds-nav-item') as HTMLElement;
    const label = document.querySelector<HTMLElement>('.ds-nav-label') as HTMLElement;
    expect(getComputedStyle(item).height).toBe('44px');
    expect(getComputedStyle(label).display).not.toBe('none');
  });
});

describe('narrow-viewport navigation drawer', () => {
  /** The shell renders one SideNav in `.ds-app`, the drawer renders another. */
  function shell(bp: string, extra = ''): void {
    document.body.innerHTML = `
      <div class="distill-studio-root" data-bp="${bp}">
        <div class="ds-app"><nav class="ds-sidenav" aria-label="主导航"></nav></div>
        ${extra}
      </div>`;
  }

  const links = Array.from(
    { length: 10 },
    (_, index) => `
      <a class="ds-nav-item" href="#view-${index}">
        <span class="ds-nav-label">视图 ${index}</span>
      </a>`,
  ).join('');

  it('keeps the drawer sidebar visible while the persistent sidebar stays hidden', () => {
    injectStyles();

    for (const bp of ['xs', 'sm']) {
      shell(bp, `<div class="ds-drawer"><nav class="ds-sidenav">${links}</nav></div>`);

      const drawerNav = document.querySelector<HTMLElement>(
        '.ds-drawer > .ds-sidenav',
      ) as HTMLElement;
      expect(getComputedStyle(drawerNav).display, bp).toBe('flex');

      const labels = [...document.querySelectorAll<HTMLElement>('.ds-drawer .ds-nav-label')];
      expect(labels, bp).toHaveLength(10);
      for (const label of labels) {
        expect(getComputedStyle(label).display, bp).not.toBe('none');
        expect(getComputedStyle(label).visibility, bp).not.toBe('hidden');
      }

      const items = [...document.querySelectorAll<HTMLElement>('.ds-drawer .ds-nav-item')];
      for (const item of items) {
        expect(getComputedStyle(item).display, bp).not.toBe('none');
        expect(getComputedStyle(item).height, bp).toBe('44px');
      }

      // The persistent sidebar in the app grid stays hidden at these widths.
      const appNav = document.querySelector<HTMLElement>('.ds-app > .ds-sidenav') as HTMLElement;
      expect(getComputedStyle(appNav).display, bp).toBe('none');
    }
  });

  it('leaves the md drawer and the md/desktop sidebar untouched', () => {
    injectStyles();
    // At md the rail is visible and the drawer sidebar is a normal flex column.
    shell('md', `<div class="ds-drawer"><nav class="ds-sidenav">${links}</nav></div>`);
    const appNav = document.querySelector<HTMLElement>('.ds-app > .ds-sidenav') as HTMLElement;
    expect(getComputedStyle(appNav).display).toBe('flex');
    const drawerNav = document.querySelector<HTMLElement>(
      '.ds-drawer > .ds-sidenav',
    ) as HTMLElement;
    expect(getComputedStyle(drawerNav).display).toBe('flex');
  });
});

describe('embed shell layout', () => {
  function embed(bp: string, navOpen = false): void {
    document.body.innerHTML = `
      <div class="distill-studio-root" data-embed="true" data-bp="${bp}"
        ${navOpen ? 'data-nav-open="true"' : ''}>
        <div class="ds-app" data-embed="true">
          <nav class="ds-embed-subnav"></nav>
          <main class="ds-main"></main>
        </div>
      </div>`;
  }

  it('stays a single full-width column with a subnav row at every breakpoint', () => {
    injectStyles();

    for (const bp of ['lg', 'md', 'sm', 'xs']) {
      embed(bp);
      const app = document.querySelector<HTMLElement>('.ds-app') as HTMLElement;
      const style = getComputedStyle(app);
      expect(style.gridTemplateColumns, bp).toBe('minmax(0, 1fr)');
      expect(style.gridTemplateRows, bp).toBe('auto minmax(0, 1fr)');
      expect(style.gridTemplateAreas, bp).toBe("'subnav' 'main'");
    }
  });

  it('is not collapsed by the navigation-open rules that widen the md rail', () => {
    injectStyles();
    embed('md', true);
    const app = document.querySelector<HTMLElement>('.ds-app') as HTMLElement;
    const style = getComputedStyle(app);
    expect(style.gridTemplateColumns).toBe('minmax(0, 1fr)');
    expect(style.gridTemplateAreas).toBe("'subnav' 'main'");
  });

  it('leaves the non-embed shell cascade unchanged', () => {
    injectStyles();

    document.body.innerHTML =
      '<div class="distill-studio-root" data-bp="lg"><div class="ds-app"></div></div>';
    const rail = document.querySelector<HTMLElement>('.ds-app') as HTMLElement;
    expect(getComputedStyle(rail).gridTemplateColumns).toBe('var(--sidenav-width) 1fr');

    document.body.innerHTML =
      '<div class="distill-studio-root" data-bp="md"><div class="ds-app"></div></div>';
    const md = document.querySelector<HTMLElement>('.ds-app') as HTMLElement;
    expect(getComputedStyle(md).gridTemplateColumns).toBe('var(--sidenav-rail) 1fr');

    for (const bp of ['sm', 'xs']) {
      document.body.innerHTML = `<div class="distill-studio-root" data-bp="${bp}"><div class="ds-app"></div></div>`;
      const narrow = document.querySelector<HTMLElement>('.ds-app') as HTMLElement;
      expect(getComputedStyle(narrow).gridTemplateColumns, bp).toBe('1fr');
      expect(getComputedStyle(narrow).gridTemplateRows, bp).toBe('48px 1fr');
      expect(getComputedStyle(narrow).gridTemplateAreas, bp).toBe("'top' 'main'");
    }
  });

  it('keeps the embed main column shrinkable and the subnav on the first row', () => {
    injectStyles();
    embed('xs');
    // `min-width: 0` lets the main column shrink instead of pushing a
    // horizontal scrollbar, and the subnav owns the first named row.
    const main = document.querySelector<HTMLElement>('.ds-main') as HTMLElement;
    const subnav = document.querySelector<HTMLElement>('.ds-embed-subnav') as HTMLElement;
    expect(getComputedStyle(main).minWidth).toBe('0px');
    expect(getComputedStyle(subnav).gridArea).toBe('subnav');
  });
});

describe('playground layout sizing', () => {
  it('keeps a 360px sticky parameter column at 1024px and wider', () => {
    injectStyles();
    document.body.innerHTML = `
      <div class="distill-studio-root" data-bp="lg">
        <div class="ds-pg-layout"><div class="ds-pg-params"></div></div>
      </div>`;
    const layout = document.querySelector<HTMLElement>('.ds-pg-layout') as HTMLElement;
    const params = document.querySelector<HTMLElement>('.ds-pg-params') as HTMLElement;
    expect(getComputedStyle(layout).gridTemplateColumns).toBe('minmax(0, 1fr) 360px');
    expect(getComputedStyle(params).position).toBe('sticky');
    expect(getComputedStyle(params).top).toBe('72px');
  });

  it('stacks the playground below the lg container breakpoint', () => {
    injectStyles();
    // The params panel moves into the drawer at md and below; the remaining
    // secondary cards stack into a single column.
    for (const bp of ['md', 'sm', 'xs']) {
      document.body.innerHTML = `<div class="distill-studio-root" data-bp="${bp}"><div class="ds-pg-layout"></div></div>`;
      const layout = document.querySelector<HTMLElement>('.ds-pg-layout') as HTMLElement;
      expect(getComputedStyle(layout).gridTemplateColumns, bp).toBe('minmax(0, 1fr)');
    }
  });
});

describe('drawer sizing', () => {
  it('caps the drawer between 420 and 560px and lets it span narrow hosts', () => {
    injectStyles();
    // `min()` is not modelled by jsdom's computed style, so assert the rule
    // source: a 520px cap keeps 768px-viewport drawers inside the 420–560 band.
    expect(CSS).toMatch(/\.ds-drawer\s*\{[^}]*width:\s*min\(520px,\s*100%\)/);
    expect(CSS).not.toMatch(/\.ds-drawer\s*\{[^}]*width:\s*min\(580px/);
  });

  it('anchors the drawer to the right inside the fixed overlay', () => {
    injectStyles();
    document.body.innerHTML = `
      <div class="distill-studio-root">
        <div class="ds-drawer-overlay"><div class="ds-drawer"></div></div>
      </div>`;
    const overlay = document.querySelector<HTMLElement>('.ds-drawer-overlay') as HTMLElement;
    const drawer = document.querySelector<HTMLElement>('.ds-drawer') as HTMLElement;
    expect(getComputedStyle(overlay).position).toBe('fixed');
    expect(getComputedStyle(drawer).position).toBe('absolute');
    expect(getComputedStyle(drawer).right).toBe('0px');
  });
});

describe('suite chip wrapping', () => {
  function rule(selector: string): CSSStyleRule {
    const sheet = document.styleSheets[0] as CSSStyleSheet;
    for (const item of Array.from(sheet.cssRules)) {
      if (item instanceof CSSStyleRule && item.selectorText === selector) return item;
    }
    throw new Error(`missing rule ${selector}`);
  }

  it('removes the 220px cap from wrapping badge chips', () => {
    injectStyles();
    const style = rule(".ds-badge[data-wrap='true']").style;
    expect(style.maxWidth).toBe('100%');
    expect(style.whiteSpace).toBe('normal');
    expect(style.height).toBe('auto');
    expect(style.textOverflow).not.toBe('ellipsis');
  });
});

describe('raw config editor', () => {
  function rule(selector: string): CSSStyleRule {
    const sheet = document.styleSheets[0] as CSSStyleSheet;
    for (const item of Array.from(sheet.cssRules)) {
      if (item instanceof CSSStyleRule && item.selectorText === selector) return item;
    }
    throw new Error(`missing rule ${selector}`);
  }

  it('keeps the editor monospaced and 420px tall despite the root font shorthand', () => {
    injectStyles();
    const editor = rule('.distill-studio-root .ds-raw-editor');
    // `font: inherit` on root textareas has a higher specificity than a bare
    // `.ds-raw-editor`, so the font family must be set through a descendant
    // selector to actually win.
    expect(editor.style.fontFamily).toBe('var(--font-mono)');
    expect(editor.style.minHeight).toBe('420px');
    expect(editor.style.resize).toBe('vertical');

    document.body.innerHTML = `
      <div class="distill-studio-root">
        <div class="ds-raw-wrap">
          <pre class="ds-raw-gutter"></pre>
          <textarea class="ds-textarea ds-raw-editor"></textarea>
        </div>
      </div>`;
    const node = document.querySelector<HTMLElement>('.ds-raw-editor') as HTMLElement;
    expect(getComputedStyle(node).minHeight).toBe('420px');
    expect(getComputedStyle(node).resize).toBe('vertical');
  });

  it('matches the line-number gutter to the editor line box', () => {
    injectStyles();
    const gutterRule = rule('.distill-studio-root .ds-raw-gutter');
    expect(gutterRule.style.minHeight).toBe('420px');
    expect(gutterRule.style.fontFamily).toBe('var(--font-mono)');
    expect(gutterRule.style.lineHeight).toBe('1.6');
    expect(gutterRule.style.overflow).toBe('hidden');
  });
});

describe('training monitor sizing', () => {
  it('fixes the log tail at 320px with internal scrolling', () => {
    injectStyles();
    document.body.innerHTML = '<div class="ds-logtail" role="log"></div>';
    const log = document.querySelector<HTMLElement>('.ds-logtail') as HTMLElement;
    const style = getComputedStyle(log);
    expect(style.height).toBe('320px');
    expect(style.maxHeight).toBe('320px');
    expect(style.overflowY).toBe('auto');
  });

  it('fixes the loss chart at 180px and spans the card width', () => {
    injectStyles();
    document.body.innerHTML = `
      <div class="ds-loss-chart">
        <svg class="ds-chart-svg ds-loss-svg"></svg>
      </div>`;
    const svg = document.querySelector<HTMLElement>('.ds-loss-svg') as HTMLElement;
    expect(getComputedStyle(svg).height).toBe('180px');
    expect(getComputedStyle(svg).width).toBe('100%');
  });

  it('stacks the two monitor cards below 1024px', () => {
    injectStyles();
    for (const bp of ['md', 'sm', 'xs']) {
      document.body.innerHTML = `<div class="distill-studio-root" data-bp="${bp}"><div class="ds-monitor-grid"></div></div>`;
      const grid = document.querySelector<HTMLElement>('.ds-monitor-grid') as HTMLElement;
      expect(getComputedStyle(grid).gridTemplateColumns, bp).toBe('minmax(0, 1fr)');
    }
  });
});
