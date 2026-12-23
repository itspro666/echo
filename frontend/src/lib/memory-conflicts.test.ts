import { describe, expect, it } from "vitest";

import { getRelatedMemoryId } from "./memory-conflicts";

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
