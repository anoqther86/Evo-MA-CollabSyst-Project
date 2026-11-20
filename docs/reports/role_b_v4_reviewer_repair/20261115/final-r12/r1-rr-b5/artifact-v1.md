# Java HashMap: Null Keys/Values and Synchronization

HashMap permits null values and the null key.

A null return from get() does not necessarily mean the key is absent; the map may explicitly map the key to null. Use containsKey() to distinguish these cases.

HashMap is not synchronized.

If multiple threads access a HashMap concurrently and at least one thread modifies the map structurally, it must be synchronized externally.

A structural modification is any operation that adds or deletes one or more mappings; merely changing the value associated with an existing key is not a structural modification.

External synchronization is typically accomplished by synchronizing on an object that naturally encapsulates the map. If no such object exists, wrap the map using Collections.synchronizedMap, preferably at creation time.

Source: https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/HashMap.html

## Evidence

- **C1** (line 3) → S1
  - Quote: This implementation provides all of the optional map operations, and permits null values and the null key.
  - Conditions: Java SE 21 HashMap documentation; behavior may differ in other implementations or versions.
- **C2** (line 5) → S1
  - Quote: A return value of null does not necessarily indicate that the map contains no mapping for the key; it's also possible that the map explicitly maps the key to null . The containsKey operation may be used to distinguish these two cases.
  - Conditions: Java SE 21 HashMap documentation; applies to get() return value semantics.
- **C3** (line 7) → S1
  - Quote: Note that this implementation is not synchronized.
  - Conditions: Java SE 21 HashMap documentation.
- **C4** (line 9) → S1
  - Quote: If multiple threads access a hash map concurrently, and at least one of the threads modifies the map structurally, it must be synchronized externally.
  - Conditions: Java SE 21 HashMap documentation; structural modification is defined separately.
- **C5** (line 11) → S1
  - Quote: A structural modification is any operation that adds or deletes one or more mappings; merely changing the value associated with a key that an instance already contains is not a structural modification.
  - Conditions: Java SE 21 HashMap documentation.
- **C6** (line 13) → S1
  - Quote: This is typically accomplished by synchronizing on some object that naturally encapsulates the map. If no such object exists, the map should be "wrapped" using the Collections.synchronizedMap method. This is best done at creation time, to prevent accidental unsynchronized access to the map:
  - Conditions: Java SE 21 HashMap documentation; synchronizedMap is a wrapper approach, not a guarantee for all concurrent access patterns.

- S1: <https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/HashMap.html>; event: `event-3`; origin: `public_web_fetch`

Quotes establish provenance, not semantic support.
