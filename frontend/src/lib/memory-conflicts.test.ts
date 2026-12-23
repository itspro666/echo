import { describe, expect, it } from "vitest";

import { getRelatedMemoryId, splitMemories } from "./memory-conflicts";

describe("getRelatedMemoryId", () => {
  it("returns the related memory from the latest linked version event", () => {
    const versions = [
      { related_memory_id: null },
      { related_memory_id: "older-pair" },
      { related_memory_id: "current-pair" },
    ];

    expect(getRelatedMemoryId(versions)).toBe("current-pair");
  });

  it("ignores later version events that do not reference another memory", () => {
    const versions = [
      { related_memory_id: "linked-pair" },
      { related_memory_id: null },
      { related_memory_id: null },
    ];

    expect(getRelatedMemoryId(versions)).toBe("linked-pair");
  });

  it("returns null when no related memory is recorded", () => {
    expect(getRelatedMemoryId([{ related_memory_id: null }])).toBeNull();
    expect(getRelatedMemoryId([])).toBeNull();
  });
});

describe("splitMemories", () => {
  it("separates disputed memories from the ones the user can act on", () => {
    const { active, disputed } = splitMemories([
      { verification_status: "ai_extracted" },
      { verification_status: "disputed" },
      { verification_status: "user_confirmed" },
    ]);

    expect(active.map((memory) => memory.verification_status)).toEqual([
      "ai_extracted",
      "user_confirmed",
    ]);
    expect(disputed.map((memory) => memory.verification_status)).toEqual(["disputed"]);
  });

  it("returns empty groups for an empty list", () => {
    expect(splitMemories([])).toEqual({ active: [], disputed: [] });
  });
});
