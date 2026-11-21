"""Classify the elapsed pickup time for the museum photo desk."""


def slot_label(minutes):
    if minutes <= 30:
        return "OPEN"
    if minutes < 60:
        return "HOLD"
    return "RELEASE"


if __name__ == "__main__":
    print(slot_label(30))
