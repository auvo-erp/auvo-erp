import { describe, expect, it } from "vitest";

import type { FieldDefinition } from "../api/fields";
import { customPayload } from "./CustomFields";

function def(key: string, field_type: FieldDefinition["field_type"], default_value: unknown = null): FieldDefinition {
  return {
    id: key,
    entity: "party",
    key,
    label: key,
    help_text: null,
    field_type,
    required: false,
    default_value,
    config: {},
    group_name: null,
    position: 0,
    searchable: false,
    is_personal: false,
    sensitivity: "normal",
    special_category: false,
    purpose: null,
    legal_basis: null,
    retention_rule: null,
    archived_at: null,
    created_at: "",
    updated_at: "",
  } as FieldDefinition;
}

const defs = [def("branche", "text", "Druck"), def("rabatt", "decimal"), def("vip", "boolean"), def("tags", "multiselect")];

describe("customPayload", () => {
  it("sendet beim Bearbeiten nur geänderte Felder", () => {
    const base = { branche: "Alt", rabatt: 2.5, vip: true, tags: ["a"] };
    expect(customPayload(defs, { rabatt: "3,5" }, base, false)).toEqual({ rabatt: "3,5" });
    expect(customPayload(defs, {}, base, false)).toEqual({});
  });

  it("leert geänderte Felder mit null", () => {
    expect(customPayload(defs, { branche: "  ", tags: [] }, { branche: "Alt", tags: ["a"] }, false)).toEqual({
      branche: null,
      tags: null,
    });
  });

  it("sendet beim Anlegen alle Felder mit Standardwerten", () => {
    expect(customPayload(defs, { vip: true }, undefined, true)).toEqual({
      branche: "Druck",
      rabatt: null,
      vip: true,
      tags: null,
    });
  });

  it("ohne Definitionen leer", () => {
    expect(customPayload(undefined, { x: "1" }, undefined, true)).toEqual({});
  });
});
