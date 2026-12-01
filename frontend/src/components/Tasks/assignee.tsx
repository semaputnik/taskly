import { useQuery } from "@tanstack/react-query"
import { Bot } from "lucide-react"
import type { BotUserRef, TaskPublic } from "@/client"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { botsQuery } from "@/lib/serverState"
import { cn } from "@/lib/utils"

import { ASSIGNED_TO_ME } from "./draft"

export { ASSIGNED_TO_ME, toAssigneeId } from "./draft"

/**
 * What the form starts from for a task: its bot user, or the user. Every task
 * has one of the two (ADR-0015).
 */
export function assigneeFormValue(task: TaskPublic): string {
  return task.assignee_bot_user?.id ?? ASSIGNED_TO_ME
}

/**
 * The picker's Me choice. Until the user is known there is no id to send for
 * them, and an assignee can't be removed, so picking Me then would be
 * dropped: it waits, disabled, and is named without an email it doesn't have
 * yet. A draft loses nothing by it — created without an assignee, a task is
 * the user's anyway.
 */
export function meOption(currentUserEmail: string | undefined): {
  label: string
  disabled: boolean
} {
  return currentUserEmail
    ? { label: `Me (${currentUserEmail})`, disabled: false }
    : { label: "Me", disabled: true }
}

export function useBotUsers() {
  return useQuery(botsQuery())
}

interface AssigneeSelectProps {
  value: string | undefined
  onChange: (value: string) => void
  currentUserEmail?: string
  /**
   * The bot user the task is already assigned to. A deleted one stays on its
   * tasks (FR-08.21) but is no longer among the bot users to pick, so it is
   * offered here, marked deleted, only to keep what the task has.
   */
  current?: BotUserRef | null
  /** Styling for the trigger, so the control can sit flat in a property list. */
  className?: string
  /** So a label elsewhere can name the control. */
  id?: string
}

/** Who a task can be assigned to: the user or one of their bot users. */
export function AssigneeSelect({
  value,
  onChange,
  currentUserEmail,
  current,
  className,
  id,
}: AssigneeSelectProps) {
  const { data: bots } = useBotUsers()
  const botOptions = (bots?.data ?? []).map((bot) => ({
    id: bot.id,
    name: bot.name,
    deleted: false,
  }))
  if (current?.deleted) {
    botOptions.push(current)
  }
  const me = meOption(currentUserEmail)

  return (
    <Select onValueChange={onChange} value={value}>
      <SelectTrigger
        id={id}
        className={cn("w-full", className)}
        aria-label="Assignee"
      >
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={ASSIGNED_TO_ME} disabled={me.disabled}>
          {me.label}
        </SelectItem>
        {botOptions.map((bot) => (
          <SelectItem key={bot.id} value={bot.id} disabled={bot.deleted}>
            <Bot className="text-muted-foreground" aria-hidden />
            {bot.deleted ? `${bot.name} (deleted)` : bot.name}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
