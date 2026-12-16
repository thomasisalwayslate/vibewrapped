"""vibewrapped's colours, shared by the terminal cards and the Wrapped slides. The wordmark files come from
`scripts/brand.py`."""

ACCENT = "#FF5C38"  # what needed you, such as a limit
# What you read is blue: four steps from navy to sky for charts, and a grey-blue for a fourth series. The
# terminal draws each as the nearest of its 256 colours when it has no others.
NAVY, DEEP, BLUE, SKY, STEEL = "#29366F", "#3B5DC9", "#41A6F6", "#73EFF7", "#94B0C2"
NEAREST = {ACCENT: 202, NAVY: 60, DEEP: 62, BLUE: 75, SKY: 123}
