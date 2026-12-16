import { useQuery } from "@tanstack/react-query"
import { ChevronDown } from "lucide-react"
import { useState } from "react"

import { DayField } from "@/components/Common/DayField"
import {
  ChoiceFilter,
  ChoiceOptions,
  OrderMenu as CommonOrderMenu,
  control,
  Filter,
  PickSheet,
} from "@/components/Common/FilterRow"
import { Checkbox } from "@/components/ui/checkbox"
import { Label } from "@/components/ui/label"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { Sheet, SheetTrigger } from "@/components/ui/sheet"
import { useIsPhone } from "@/hooks/useIsPhone"
import { projectsQuery, tagsQuery } from "@/lib/serverState"
import { cn } from "@/lib/utils"
import { useBotUsers } from "./assignee"
import { orderChoice, scheduledLabel, timeLabel } from "./listWords"
import { PriorityOption } from "./priority"
import { clearedFilters, hasActiveFilters, type TaskSearch } from "./search"
import { StatusOption } from "./status"
import {
  describeStatusFilter,
  isOpenFilter,
  OPEN_STATUS_VALUES,
  type OpenStatus,
  STATUS_LABELS,
} from "./statuses"
import { PRIORITIES } from "./writes"

/**
 * Which choice the status menu marks. Every open status is the baseline, so
 * it is no narrowing at all. A URL naming some other set of them matches no
 * single choice; the button still says what it filters.
 */
function singleStatus(statuses: OpenStatus[] | undefined): string | undefined {
  if (!statuses || isOpenFilter(statuses)) return undefined
  return statuses.length === 1 ? statuses[0] : undefined
}

/**
 * The time filter's two questions: overdue, and a range of due days. It is
 * the only filter that is not a pick from a list, and is in a popover on a
 * wide screen and in the More sheet on a phone.
 */
function TimeFields({
  search,
  onChange,
}: {
  search: TaskSearch
  onChange: (next: Partial<TaskSearch>) => void
}) {
  return (
    <div className="flex flex-col gap-3.5">
      <Label className="min-h-6 gap-2.5 font-normal pointer-coarse:min-h-11">
        <Checkbox
          checked={search.overdue === true}
          onCheckedChange={(checked) =>
            onChange({ overdue: checked === true ? true : undefined })
          }
        />
        Overdue
      </Label>
      <div className="flex flex-col gap-1.5">
        <Label className="text-ink-3 text-xs font-normal">Due from</Label>
        <DayField
          label="Due from"
          value={search.due_from}
          onChange={(day) => onChange({ due_from: day ?? undefined })}
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label className="text-ink-3 text-xs font-normal">Due to</Label>
        <DayField
          label="Due to"
          value={search.due_to}
          onChange={(day) => onChange({ due_to: day ?? undefined })}
        />
      </div>
    </div>
  )
}

/** Clears the time filter's three parts. */
const NO_TIME = { overdue: undefined, due_from: undefined, due_to: undefined }

/**
 * The time filter: overdue, or a range of due dates. Two kinds of question in
 * one menu, since a day is all either one is about.
 */
function TimeFilter({
  search,
  onChange,
}: {
  search: TaskSearch
  onChange: (next: Partial<TaskSearch>) => void
}) {
  const label = timeLabel(search)
  return (
    <Filter
      noun="Time"
      anyLabel="Any time"
      value={label}
      onRemove={() => onChange(NO_TIME)}
      menu={(button) => (
        <Popover>
          <PopoverTrigger asChild>{button}</PopoverTrigger>
          <PopoverContent align="start" aria-label="Time" className="w-64">
            <TimeFields search={search} onChange={onChange} />
          </PopoverContent>
        </Popover>
      )}
    />
  )
}

/**
 * The scheduled filter's two questions: tasks planned for no day, and a
 * range of planned days. A task with no plan is in no range, so choosing one
 * drops the other rather than asking for a list that can only be empty.
 */
function ScheduledFields({
  search,
  onChange,
}: {
  search: TaskSearch
  onChange: (next: Partial<TaskSearch>) => void
}) {
  return (
    <div className="flex flex-col gap-3.5">
      <Label className="min-h-6 gap-2.5 font-normal pointer-coarse:min-h-11">
        <Checkbox
          checked={search.unscheduled === true}
          onCheckedChange={(checked) =>
            onChange(
              checked === true
                ? {
                    unscheduled: true,
                    scheduled_from: undefined,
                    scheduled_to: undefined,
                  }
                : { unscheduled: undefined },
            )
          }
        />
        Not scheduled
      </Label>
      <div className="flex flex-col gap-1.5">
        <Label className="text-ink-3 text-xs font-normal">Scheduled from</Label>
        <DayField
          label="Scheduled from"
          value={search.scheduled_from}
          onChange={(day) =>
            onChange({
              scheduled_from: day ?? undefined,
              ...(day ? { unscheduled: undefined } : {}),
            })
          }
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label className="text-ink-3 text-xs font-normal">Scheduled to</Label>
        <DayField
          label="Scheduled to"
          value={search.scheduled_to}
          onChange={(day) =>
            onChange({
              scheduled_to: day ?? undefined,
              ...(day ? { unscheduled: undefined } : {}),
            })
          }
        />
      </div>
    </div>
  )
}

/** Clears the scheduled filter's three parts. */
const NO_SCHEDULE = {
  unscheduled: undefined,
  scheduled_from: undefined,
  scheduled_to: undefined,
}

/**
 * The scheduled filter, beside the time filter: a range of planned days, or
 * the tasks not planned for any day yet.
 */
function ScheduledFilter({
  search,
  onChange,
}: {
  search: TaskSearch
  onChange: (next: Partial<TaskSearch>) => void
}) {
  return (
    <Filter
      noun="Schedule"
      anyLabel="Any schedule"
      value={scheduledLabel(search)}
      onRemove={() => onChange(NO_SCHEDULE)}
      menu={(button) => (
        <Popover>
          <PopoverTrigger asChild>{button}</PopoverTrigger>
          <PopoverContent align="start" aria-label="Schedule" className="w-64">
            <ScheduledFields search={search} onChange={onChange} />
          </PopoverContent>
        </Popover>
      )}
    />
  )
}

type Sort = NonNullable<TaskSearch["sort"]>

/** The orders the list can be put in, the list's own first. */
const ORDERS: { sort: Sort | undefined; label: string }[] = [
  { sort: undefined, label: "Newest first" },
  { sort: "due_date", label: "Due date" },
  { sort: "scheduled_date", label: "Scheduled" },
  { sort: "priority", label: "Priority" },
  { sort: "created_at", label: "Filed" },
]

/**
 * The order menu, at the row's right. The list opens newest first with each
 * subtask under its root; the others order it flat. Choosing one gives
 * it the direction it naturally runs in, and choosing it again reverses it,
 * which the menu says beside the order that is in force (FR-06.4).
 */
function OrderMenu({
  search,
  onOrder,
}: {
  search: TaskSearch
  onOrder: (sort: Sort | undefined) => void
}) {
  const { label } = orderChoice(search)
  return (
    <CommonOrderMenu
      label={label}
      description="Choose how the list is ordered."
      selected={search.sort ?? "default"}
      choices={ORDERS.map(({ sort, label: name }) => ({
        key: sort ?? "default",
        label: name,
        reverses: Boolean(sort && sort === search.sort),
      }))}
      onChoose={(key) => onOrder(key === "default" ? undefined : (key as Sort))}
    />
  )
}

/**
 * The row of filters over the task list, and the order menu at its end.
 *
 * Each filter is a quiet text button that opens a menu; one that is set is
 * said in ink, a weight up, in place of its "Any …", with an × to drop it.
 * Nothing is hidden by being closed: a set filter is always on the row, so
 * a list narrowed by a control you cannot see cannot happen. "Clear" at the
 * end of the filters drops them all and leaves the order alone.
 *
 * Every filter that is set narrows the list further — they combine with AND,
 * never OR (FR-06.3) — and each one lives in the URL, so a view can be shared
 * or reloaded.
 */
export function TaskFilters({
  search,
  onChange,
  onOrder,
}: {
  search: TaskSearch
  onChange: (next: Partial<TaskSearch>) => void
  onOrder: (sort: Sort | undefined) => void
}) {
  const { data: bots } = useBotUsers()
  const { data: projects } = useQuery(projectsQuery())
  const { data: tags } = useQuery(tagsQuery())

  const botName = (id: string) =>
    bots?.data.find((bot) => bot.id === id)?.name ?? "A bot user"
  const projectName = (id: string) =>
    projects
      ? (projects.data.find((project) => project.id === id)?.name ??
        "Unknown project")
      : "Loading…"
  // Tag names are free text, so a tag could be called "any". The menu holds
  // ids to keep the sentinel out of the reader's namespace; the URL keeps the
  // name, which is what the API filters by.
  const tagChoices = (tags?.data ?? []).map((tag) => ({
    value: tag.id,
    label: tag.name,
  }))

  const status = describeStatusFilter(search.status)
  // On a phone the row keeps the project, the assignee and the status; the
  // priority, the tag, the time and the schedule fold behind More, since a
  // narrow row has room for the filters people reach for and no more.
  const phone = useIsPhone()
  const [moreOpen, setMoreOpen] = useState(false)
  const priorityFilter = {
    noun: "Priority",
    anyLabel: "Any priority",
    value: search.priority,
    selected: search.priority,
    choices: PRIORITIES.map((priority) => ({
      value: priority,
      label: priority,
      display: <PriorityOption priority={priority} />,
    })),
    onChange: (value: string | undefined) =>
      onChange({ priority: value as TaskSearch["priority"] }),
  }
  const tagFilter = {
    noun: "Tag",
    anyLabel: "Any tag",
    value: search.tag,
    selected: tagChoices.find((tag) => tag.label === search.tag)?.value,
    choices: tagChoices,
    onChange: (id: string | undefined) =>
      onChange({ tag: tagChoices.find((tag) => tag.value === id)?.label }),
  }

  const row = (
    <fieldset className="border-rule-strong m-0 min-w-0 text-ink-3 border-0 border-b p-0 pb-2.5 text-[13.5px]">
      <legend className="sr-only">Filters</legend>
      <div className="-ml-1.5 flex flex-wrap items-center gap-x-3 gap-y-1">
        <ChoiceFilter
          noun="Project"
          anyLabel="Any project"
          value={search.project_id && projectName(search.project_id)}
          selected={search.project_id}
          choices={(projects?.data ?? []).map((project) => ({
            value: project.id,
            label: project.name,
          }))}
          onChange={(project_id) => onChange({ project_id })}
        />
        <ChoiceFilter
          noun="Assignee"
          anyLabel="Anyone"
          value={
            search.assignee === "me"
              ? "Assigned to me"
              : search.assignee && botName(search.assignee)
          }
          selected={search.assignee}
          choices={[
            { value: "me", label: "Me" },
            ...(bots?.data ?? []).map((bot) => ({
              value: bot.id,
              label: bot.name,
            })),
          ]}
          onChange={(value) =>
            onChange({ assignee: value as TaskSearch["assignee"] })
          }
        />
        {/* Not on the row until a link asks for it: who filed a task is a
            question the lines answer themselves, and the row has room for
            the filters people reach for. A list narrowed to one still says
            so here, and it can be dropped. */}
        {search.reporter && (
          <ChoiceFilter
            noun="Created by"
            anyLabel="Anyone created"
            value={
              search.reporter === "me"
                ? "Created by me"
                : `Created by ${botName(search.reporter)}`
            }
            selected={search.reporter}
            choices={[
              { value: "me", label: "Me" },
              ...(bots?.data ?? []).map((bot) => ({
                value: bot.id,
                label: bot.name,
              })),
            ]}
            onChange={(value) =>
              onChange({ reporter: value as TaskSearch["reporter"] })
            }
          />
        )}
        {/* Done is not among the choices: the list holds open work, and
            finished work is read in the activity log (ADR-0006). Every open
            status is the baseline, so it is "Any status", not a filter. */}
        <ChoiceFilter
          noun="Status"
          anyLabel="Any status"
          value={status}
          selected={singleStatus(search.status)}
          choices={OPEN_STATUS_VALUES.map((value) => ({
            value,
            label: STATUS_LABELS[value],
            display: <StatusOption status={value} />,
          }))}
          onChange={(value) =>
            onChange({
              status: value === undefined ? undefined : [value as OpenStatus],
            })
          }
        />
        {phone ? (
          <>
            {/* A phone's row is two rows by design, not by overflow: the
                three filters that are always there, then More and Clear at
                the left and the order at the right. Left to wrap, the order
                would be stranded alone whenever More happened to fit above
                it. */}
            <span aria-hidden className="h-0 basis-full" />
            {/* The rarer filters are folded behind More, but a set one is
                still said here, in ink, with its ×: opening it opens the
                sheet it is set in. */}
            {search.priority && (
              <Filter
                noun="Priority"
                anyLabel="Any priority"
                value={search.priority}
                onRemove={() => onChange({ priority: undefined })}
                menu={(button) => <SheetTrigger asChild>{button}</SheetTrigger>}
              />
            )}
            {search.tag && (
              <Filter
                noun="Tag"
                anyLabel="Any tag"
                value={search.tag}
                onRemove={() => onChange({ tag: undefined })}
                menu={(button) => <SheetTrigger asChild>{button}</SheetTrigger>}
              />
            )}
            {timeLabel(search) && (
              <Filter
                noun="Time"
                anyLabel="Any time"
                value={timeLabel(search)}
                onRemove={() => onChange(NO_TIME)}
                menu={(button) => <SheetTrigger asChild>{button}</SheetTrigger>}
              />
            )}
            {scheduledLabel(search) && (
              <Filter
                noun="Schedule"
                anyLabel="Any schedule"
                value={scheduledLabel(search)}
                onRemove={() => onChange(NO_SCHEDULE)}
                menu={(button) => <SheetTrigger asChild>{button}</SheetTrigger>}
              />
            )}
            <SheetTrigger asChild>
              <button type="button" className={control}>
                More
                <ChevronDown aria-hidden className="size-2.5 opacity-70" />
              </button>
            </SheetTrigger>
          </>
        ) : (
          <>
            <ChoiceFilter {...priorityFilter} />
            <ChoiceFilter {...tagFilter} />
            <TimeFilter search={search} onChange={onChange} />
            <ScheduledFilter search={search} onChange={onChange} />
          </>
        )}
        {hasActiveFilters(search) && (
          <button
            type="button"
            aria-label="Clear all filters"
            onClick={() => onChange(clearedFilters())}
            className={cn(control, "-ml-1")}
          >
            Clear
          </button>
        )}
        <div className="ml-auto">
          <OrderMenu search={search} onOrder={onOrder} />
        </div>
      </div>
      {phone && (
        <PickSheet
          title="More filters"
          description="Filter by priority, tag, time or schedule."
          done
        >
          <h3 className="text-ink-3 px-4 pt-2 pb-1 text-[12.5px]">Priority</h3>
          <ChoiceOptions {...priorityFilter} />
          <h3 className="text-ink-3 px-4 pt-4 pb-1 text-[12.5px]">Tag</h3>
          {tagChoices.length > 0 ? (
            <ChoiceOptions {...tagFilter} />
          ) : (
            <p className="text-ink-3 px-4 py-2.5 text-[15px]">No tags yet</p>
          )}
          <h3 className="text-ink-3 px-4 pt-4 pb-1 text-[12.5px]">Time</h3>
          <div className="px-4 pb-2">
            <TimeFields search={search} onChange={onChange} />
          </div>
          <h3 className="text-ink-3 px-4 pt-4 pb-1 text-[12.5px]">Schedule</h3>
          <div className="px-4 pb-2">
            <ScheduledFields search={search} onChange={onChange} />
          </div>
        </PickSheet>
      )}
    </fieldset>
  )
  return phone ? (
    <Sheet open={moreOpen} onOpenChange={setMoreOpen}>
      {row}
    </Sheet>
  ) : (
    row
  )
}
