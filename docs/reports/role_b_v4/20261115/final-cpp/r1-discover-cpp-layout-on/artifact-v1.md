# std::unique_ptr: Ownership, Destruction, and Copy/Move Semantics

std::unique_ptr is a smart pointer that owns and manages another object via a pointer. The unique_ptr itself is the owner; it is responsible for disposing of the managed object when the unique_ptr goes out of scope.

The managed object is disposed of using the associated deleter when either of the following happens: the managing unique_ptr object is destroyed; the managing unique_ptr object is assigned another pointer via operator= or reset().

The default deleter (std::default_delete) uses the delete operator, which destroys the object and deallocates the memory.

std::unique_ptr satisfies the requirements of MoveConstructible and MoveAssignable, but not CopyConstructible or CopyAssignable. Therefore, ownership can be moved but not copied.

Only non-const unique_ptr can transfer ownership to another unique_ptr. A const std::unique_ptr limits the managed object's lifetime to the scope in which the pointer was created.

If T is a derived class of base B, unique_ptr<T> is implicitly convertible to unique_ptr<B>. The default deleter of the resulting unique_ptr<B> will use operator delete for B, leading to undefined behavior unless B's destructor is virtual.

Source: https://en.cppreference.com/cpp/memory/unique_ptr

## Evidence

- **C1** (line 3) → S1
  - Quote: std::unique_ptr is a smart pointer that owns (is responsible for) and manages another object via a pointer and subsequently disposes of that object when the unique_ptr goes out of scope.
  - Conditions: Source is cppreference documentation for C++11 and later; wording is paraphrased in the report.
- **C2** (line 5) → S1
  - Quote: The object is disposed of, using the associated deleter, when either of the following happens: the managing unique_ptr object is destroyed. the managing unique_ptr object is assigned another pointer via operator= or reset() .
  - Conditions: Source is cppreference documentation for C++11 and later.
- **C3** (line 7) → S1
  - Quote: The default deleter ( std::default_delete ) uses the delete operator, which destroys the object and deallocates the memory.
  - Conditions: Source is cppreference documentation for C++11 and later.
- **C4** (line 9) → S1
  - Quote: The class satisfies the requirements of MoveConstructible and MoveAssignable , but of neither CopyConstructible nor CopyAssignable .
  - Conditions: Source is cppreference documentation for C++11 and later. The inference that ownership can be moved but not copied follows from these requirements.
- **C5** (line 11) → S1
  - Quote: Only non-const unique_ptr can transfer the ownership of the managed object to another unique_ptr . If an object's lifetime is managed by a const std :: unique_ptr , it is limited to the scope in which the pointer was created.
  - Conditions: Source is cppreference documentation for C++11 and later.
- **C6** (line 13) → S1
  - Quote: If T is a derived class of some base B , then unique_ptr &lt; T &gt; is implicitly convertible to unique_ptr &lt; B &gt; . The default deleter of the resulting unique_ptr &lt; B &gt; will use operator delete for B , leading to undefined behavior unless the destructor of B is virtual .
  - Conditions: Source is cppreference documentation for C++11 and later.

- S1: <https://en.cppreference.com/cpp/memory/unique_ptr>; event: `event-2`; origin: `public_web_fetch`

Quotes establish provenance, not semantic support.
