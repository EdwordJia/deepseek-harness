/**
 * Node half of the QA pipeline panel plugin. The browser half in `src/client/`
 * owns the sidebar tab and panel; the HTTP data endpoint lives in the separate
 * Node package `@deepseek-ai/dsh-qa-pipeline-api`.
 * @module @deepseek-ai/dsh-client-ui-qa-pipeline
 */

/** Loader-visible no-op body; the browser half carries the feature. */
export function apply(): void {}
