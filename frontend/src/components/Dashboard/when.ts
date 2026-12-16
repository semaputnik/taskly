import { isoDay } from "@/lib/dates"

/**
 * Dates the dashboard asks the API about, and the words it puts on them.
 *
 * Due and scheduled dates are plain calendar days (`YYYY-MM-DD`) with no
 * timezone of their own, so every comparison here is done in the reader's
 * local calendar (`isoDay`), never in UTC.
 */

/** The calendar day this many days after `day`, both `YYYY-MM-DD`. */
export function addDays(day: string, days: number): string {
  const [year, month, date] = day.split("-").map(Number)
  return isoDay(new Date(year, month - 1, date + days))
}

/** How many days ahead the Next 3 days band reaches. */
export const NEXT_DAYS = 3

export const today = () => isoDay(new Date())
/** The last day the Next 3 days band takes. */
export const lastNextDay = () => addDays(today(), NEXT_DAYS)
