import { useEffect, useRef } from 'react'

/**
 * Run an async callback on an interval, pausing while the tab is hidden and
 * firing once immediately when the tab becomes visible again. Uses a
 * setTimeout chain so a slow request never overlaps the next tick.
 */
export function usePolling(callback: () => void | Promise<void>, intervalMs: number, enabled = true): void {
  const callbackRef = useRef(callback)
  callbackRef.current = callback

  useEffect(() => {
    if (!enabled || intervalMs <= 0) return
    let stopped = false
    let timer: number | null = null
    let running = false

    const tick = async () => {
      if (stopped) return
      if (document.visibilityState !== 'hidden' && !running) {
        running = true
        try {
          await callbackRef.current()
        } catch {
          /* caller handles its own errors */
        } finally {
          running = false
        }
      }
      if (!stopped) timer = window.setTimeout(tick, intervalMs)
    }

    const onVisibility = () => {
      if (document.visibilityState === 'visible' && !stopped) {
        if (timer !== null) window.clearTimeout(timer)
        timer = null
        void tick()
      }
    }

    timer = window.setTimeout(tick, intervalMs)
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      stopped = true
      if (timer !== null) window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [intervalMs, enabled])
}
