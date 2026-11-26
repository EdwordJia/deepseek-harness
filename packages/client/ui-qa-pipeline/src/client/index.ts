/**
 * Browser half of the QA pipeline panel plugin: registers the sidebar tab type,
 * its guide entry, a session-header button that opens it, and the panel body.
 */
import type { Context as ClientContext } from '@deepseek-ai/cordis'
import { QaPipelinePanel } from './QaPipelinePanel.tsx'
import { QaOpenButton, type QaOpenInjected } from './QaOpenButton.tsx'
import type {} from '@deepseek-ai/dsh-client-ui-sidebar-right/client'
import type {} from '@deepseek-ai/dsh-client-ui-renderer/client'
import type {} from '@deepseek-ai/dsh-client-ui-slots'
import type {} from '@deepseek-ai/dsh-client-ui-conversation/client'

export const inject = ['sidebarRightTabs', 'sidebarRight', 'slots']

const ID = '@deepseek-ai/dsh-client-ui-qa-pipeline'
const KIND = 'qa-pipeline'

export function apply(ctx: ClientContext): void {
  ctx.effect(() => ctx.sidebarRightTabs.register({
    id: ID,
    kind: KIND,
    title: () => 'QA 流水线',
    guide: [{
      id: KIND,
      order: 10,
      title: () => 'QA 流水线',
      description: () => '案件表 / 三色判定 / blocker 递减',
    }],
  }), 'ui-qa-pipeline: tab type')

  ctx.slots.inject('sidebar.right.pane.tab', () => ctx.slots.register({
    name: 'sidebar.right.pane.tab',
    key: ID,
  }, QaPipelinePanel))

  ctx.slots.inject('conversation.session.header.actions', () => ctx.slots.register({
    name: 'conversation.session.header.actions',
    id: 'qa-pipeline-open',
    order: 30,
    inject: (): QaOpenInjected => ({ open: () => { ctx.sidebarRight.openTab(KIND, {}) } }),
  }, QaOpenButton))
}
