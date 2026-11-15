# Java HashMap: Nulls and Synchronization

- Null keys: HashMap permits the null key.
- Null values: HashMap permits null values.
- Synchronization: HashMap is not synchronized.
- External synchronization: If multiple threads access a HashMap concurrently and at least one thread modifies the map structurally, it must be synchronized externally. A structural modification is any operation that adds or deletes one or more mappings; merely changing the value associated with an existing key is not a structural modification.
- Recommended wrapping: If no object naturally encapsulates the map, wrap it at creation time with `Map m = Collections.synchronizedMap(new HashMap(...));`.
- Null return ambiguity: A null return from `get()` does not necessarily indicate that the map contains no mapping for the key; it is also possible that the map explicitly maps the key to null. Use `containsKey()` to distinguish these cases.

Source: https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/HashMap.html

## Evidence

- **C1** (line 3) → S1
  - Quote: Hash table based implementation of the Map interface. This implementation provides all of the optional map operations, and permits null values and the null key.
  - Conditions: Java SE 21 HashMap documentation; applies to java.util.HashMap.
- **C2** (line 4) → S1
  - Quote: Hash table based implementation of the Map interface. This implementation provides all of the optional map operations, and permits null values and the null key.
  - Conditions: Java SE 21 HashMap documentation; applies to java.util.HashMap.
- **C3** (line 5) → S1
  - Quote: Note that this implementation is not synchronized.
  - Conditions: Java SE 21 HashMap documentation; applies to java.util.HashMap.
- **C4** (line 6) → S1
  - Quote: If multiple threads access a hash map concurrently, and at least one of the threads modifies the map structurally, it must be synchronized externally. (A structural modification is any operation that adds or deletes one or more mappings; merely changing the value associated with a key that an instance already contains is not a structural modification.)
  - Conditions: Java SE 21 HashMap documentation; applies to java.util.HashMap.
- **C5** (line 7) → S1
  - Quote: If no such object exists, the map should be "wrapped" using the Collections.synchronizedMap method. This is best done at creation time, to prevent accidental unsynchronized access to the map: Map m = Collections.synchronizedMap(new HashMap(...));
  - Conditions: Java SE 21 HashMap documentation; applies to java.util.HashMap.
- **C6** (line 8) → S1
  - Quote: A return value of null does not necessarily indicate that the map contains no mapping for the key; it's also possible that the map explicitly maps the key to null . The containsKey operation may be used to distinguish these two cases.
  - Conditions: Java SE 21 HashMap documentation; applies to java.util.HashMap.

- S1: <https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/HashMap.html>; event: `event-2`; origin: `public_web_fetch`

Quotes establish provenance, not semantic support.
