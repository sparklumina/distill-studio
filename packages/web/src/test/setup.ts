/**
 * Shared test setup.
 *
 * React 19 requires an explicit act environment flag for `createRoot` renders
 * outside the automatic JSX runtime, and the embed tests mount into jsdom.
 */
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
