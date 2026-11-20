# Java HashMap: Null Keys/Values and Synchronization

## Null keys and values
- HashMap permits one null key and any number of null values.
- The Java SE 21 documentation states that HashMap "permits null values and the null key."
- A null return from get() does not necessarily mean the key is absent; the key may be explicitly mapped to null. Use containsKey() to distinguish these cases.

## Synchronization
- HashMap is not synchronized.
- If multiple threads access a HashMap concurrently and at least one thread modifies the map structurally, external synchronization is required.
- A structural modification is any operation that adds or deletes one or more mappings; merely changing the value associated with an existing key is not a structural modification.
- External synchronization can be achieved by synchronizing on an object that naturally encapsulates the map, or by wrapping the map with Collections.synchronizedMap at creation time.

## Guidance for coding agents
- For concurrent workloads, consider a concurrent map implementation because it provides a safer scalable option.
- If using Collections.synchronizedMap, wrap the map at creation time to prevent accidental unsynchronized access.
- Do not rely on fail-fast iterator behavior for correctness; it is best-effort and should be used only to detect bugs.

## Limitations
- This report is based on Oracle Java SE 21 documentation. Behavior may differ in other Java versions or implementations.
- The documentation does not guarantee iteration order; HashMap makes no guarantees as to the order of the map.

Source: https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/HashMap.html

## Evidence

- **C1** (line 4) → S1
  - Quote: permits null values and the null key
  - Conditions: Java SE 21 documentation; other versions may differ.
- **C2** (line 9) → S1
  - Quote: Note that this implementation is not synchronized.
  - Conditions: Java SE 21 documentation.
- **C3** (line 10) → S1
  - Quote: If multiple threads access a hash map concurrently, and at least one of the threads modifies the map structurally, it must be synchronized externally.
  - Conditions: Java SE 21 documentation.
- **C4** (line 11) → S1
  - Quote: A structural modification is any operation that adds or deletes one or more mappings; merely changing the value associated with a key that an instance already contains is not a structural modification.
  - Conditions: Java SE 21 documentation.
- **C5** (line 12) → S1
  - Quote: This is typically accomplished by synchronizing on some object that naturally encapsulates the map. If no such object exists, the map should be "wrapped" using the Collections.synchronizedMap method. This is best done at creation time, to prevent accidental unsynchronized access to the map
  - Conditions: Java SE 21 documentation.

- S1: <https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/HashMap.html>; event: `event-2`; origin: `public_web_fetch`

Quotes establish provenance, not semantic support.
