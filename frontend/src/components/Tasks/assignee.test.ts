import { describe, expect, test } from "bun:test"

import { meOption } from "./assignee"

describe("the picker's Me choice", () => {
  test("names the user by email once they are known", () => {
    expect(meOption("sam@example.com")).toEqual({
      label: "Me (sam@example.com)",
      disabled: false,
    })
  })

  test("waits, disabled and without an email, until the user is known", () => {
    expect(meOption(undefined)).toEqual({ label: "Me", disabled: true })
  })
})
