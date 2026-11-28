"""Static NYSE scheduled early closes used by the specification compiler.

Dates through 2028, America/New_York, sourced from
https://www.nyse.com/markets/hours-calendars. This table does not model
unscheduled closures or dates after 2028. Review it when extending coverage.
"""
NYSE_EARLY_CLOSES = (
    20151127, 20151224,
    20161125,
    20170703, 20171124,
    20180703, 20181123, 20181224,
    20190703, 20191129, 20191224,
    20201127, 20201224,
    20211126,
    20221125,
    20230703, 20231124,
    20240703, 20241129, 20241224,
    20250703, 20251128, 20251224,
    20261127, 20261224,
    20271126,
    20280703, 20281124,
)
