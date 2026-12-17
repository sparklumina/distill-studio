/** Runtime configuration supplied by the host page or the static app. */

export interface DistillRuntimeConfig {
  apiBase?: string;
  gatewayBase?: string;
  domainLabel?: string;
}

declare global {
  interface Window {
    __DISTILL_CONFIG__?: DistillRuntimeConfig;
  }
}

export {};

declare module '*.css?inline' {
  const css: string;
  export default css;
}
