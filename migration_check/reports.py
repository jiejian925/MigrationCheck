"""Excel evidence for validation results."""

import io
import json


def report(result):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font, PatternFill

    book = Workbook(write_only=True)

    def sheet(name, labels, rows, widths):
        tab = book.create_sheet(name)
        tab.freeze_panes = "A2"
        for column, width in zip("ABCDE", widths):
            tab.column_dimensions[column].width = width
        header = []
        for label in labels:
            cell = WriteOnlyCell(tab, label)
            cell.fill = PatternFill("solid", fgColor="12473D")
            cell.font = Font(color="FFFFFF", bold=True)
            header.append(cell)
        tab.append(header)
        for row in rows:
            cells = []
            for value in row:
                if isinstance(value, str):
                    # openpyxl interprets leading '=' as a formula unless the cell type is explicit.
                    value = "".join(c for c in value if ord(c) >= 32 or c in "\t\n\r")
                    if len(value) > 32767:
                        value = value[:32753] + " … [truncated]"
                    cell = WriteOnlyCell(tab, value)
                    cell.data_type = "s"
                    cells.append(cell)
                else:
                    cells.append(value)
            tab.append(cells)

    settings = [["Result", result["status"]], ["Mode", result["mode"]],
                ["Profile", result["profile"]], ["Rule version", result["version"]],
                ["Detail coverage", result["detail_note"]]]
    settings.extend([label, value] for label, value in result["scope"].items())
    sheet("Run summary", ["Setting", "Value"], settings, [30, 75])
    if "queries" in result:
        sheet("Checks", ["Scenario", "Expected", "Actual", "Passed"], result["checks"], [88, 30, 30, 14])
    else:
        sheet("Checks", ["Check", "Source", "Target", "Matched", "Absolute difference"],
              result["checks"], [40, 30, 30, 14, 23])
    sheet("Differences", ["Check or key", "Value or changed columns", "Source", "Target"],
          result["details"], [30, 45, 45, 45])
    sheet("Columns and rules", ["Source column", "Target column", "Override"],
          ([a, b, json.dumps(result["rules"].get(a, {}))] for a, b in result["columns"].items()),
          [35, 35, 55])
    if "queries" in result:
        sheet("Platform SQL", ["Platform", "Mode", "Filter type", "Side", "Generated query"], result["queries"],
              [37, 14, 16, 12, 90])
    content = io.BytesIO()
    book.save(content)
    return content.getvalue()
