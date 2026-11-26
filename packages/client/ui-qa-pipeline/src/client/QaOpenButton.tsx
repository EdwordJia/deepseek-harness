/**
 * Session-header button that opens the QA pipeline sidebar tab.
 */
import css from './QaOpenButton.module.css'

export interface QaOpenInjected {
  /** Open the QA pipeline tab in the right sidebar. */
  open: () => void
}

export function QaOpenButton({ open }: QaOpenInjected) {
  return (
    <button type="button" className={css.button} onClick={open} title="打开 QA 流水线面板">
      QA 流水线
    </button>
  )
}
