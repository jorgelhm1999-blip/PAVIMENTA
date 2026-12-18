"""Readable Excel workbook for pavement quantities, based on the shared measurement model."""
from pathlib import Path
from math import fsum

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from . import __version__


def write_workbook(measurements, path):
    """Export numeric quantities (not localized strings) and separate detail from totals."""
    m = measurements
    wb = Workbook()
    wb.remove(wb.active)
    wb.properties.creator = "PAVIMENTA"
    wb.properties.title = "Mediciones de pavimentos"
    wb.properties.description = "Mediciones teóricas de recintos confirmados"
    status = (f"Recintos pendientes: {m.pending_count} · Superficie sin sección: "
              f"{m.missing_area:,.2f} m² · Contorno global verificado: {'Sí' if m.verified else 'No'}")
    status = status.replace(",", "X").replace(".", ",").replace("X", ".")
    without_street = fsum(r.area for r in m.surfaces if not r.street)
    street_note = f"Sin calle: {without_street:.2f} m² confirmados sin asignación.".replace(".", ",")
    dark = "17334C"
    teal = "0D766E"

    def sheet(name, title, note, headers, rows, widths, decimals, tab_color):
        ws = wb.create_sheet(name)
        ws.sheet_view.showGridLines = False
        ws.sheet_properties.tabColor = tab_color
        last = len(headers)
        for i, line in enumerate((f"PAVIMENTA {__version__}  |  {title}", note, status, street_note), 1):
            ws.merge_cells(start_row=i, start_column=1, end_row=i, end_column=last)
            cell = ws.cell(i, 1, line)
            cell.font = Font(name="Calibri", size=16 if i == 1 else 11,
                             bold=i in (1, 3), color="FFFFFF" if i == 1 else dark)
            cell.fill = PatternFill("solid", fgColor=dark if i == 1 else ("FFF0CC" if i == 3 and (m.missing_count or m.pending_count or not m.verified) else "EAF2F5"))
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            ws.row_dimensions[i].height = 30 if i in (1, 2) else 25
        for col, header in enumerate(headers, 1):
            cell = ws.cell(6, col, header)
            cell.font = Font(name="Calibri", bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor=teal)
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            ws.column_dimensions[get_column_letter(col)].width = widths[col-1]
        ws.row_dimensions[6].height = 30
        for row_idx, values in enumerate(rows, 7):
            lines = 1
            for col, value in enumerate(values, 1):
                cell = ws.cell(row_idx, col, value)
                if isinstance(value, str):
                    # User-entered street/material names must never execute as formulas.
                    cell.data_type = "s"
                    lines = max(lines, 1 + len(value) // max(1, widths[col-1]-3))
                cell.font = Font(name="Calibri", size=11, color=dark)
                cell.alignment = Alignment(vertical="center", wrap_text=True,
                                           horizontal="right" if isinstance(value, (int, float)) else "left")
                if col in decimals:
                    cell.number_format = decimals[col]
            ws.row_dimensions[row_idx].height = max(21, 15*lines + 6)
        end = ws.max_row
        if end > 6:
            table = Table(displayName=f"Mediciones{len(wb.worksheets)}", ref=f"A6:{get_column_letter(last)}{end}")
            table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
            ws.add_table(table)
        else:
            ws.cell(7, 1, "Sin mediciones en esta hoja.")
        ws.freeze_panes = "B7"
        ws.print_title_rows = "1:6"
        ws.print_options.horizontalCentered = True
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.orientation = "landscape"
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0

    num = "#,##0.0000"
    by_street = sorted((r for r in m.materials if r.scope == "Calle"),
                       key=lambda r: (not r.street, r.street.casefold(), r.material.casefold(), r.unit))
    sheet("Mediciones por calle", "Mediciones por calle",
          "Total de cada material y unidad en cada calle. Los espesores y pavimentos de origen figuran en Desglose de capas.",
          ("Calle", "Material / partida", "Unidad", "Medición"),
          [(r.street or "Sin calle", r.material, r.unit, r.quantity) for r in by_street],
          (34, 65, 12, 21), {4: num}, teal)
    detail = sorted(m.layers, key=lambda r: (not r.street, r.street.casefold(), r.pavement.casefold(), r.order))
    sheet("Desglose de capas", "Detalle por calle y pavimento",
          "Orden desde la superficie hacia la explanada. Medición = superficie (m²) o superficie × espesor (m³).",
          ("Calle", "Pavimento", "Orden", "Material / partida", "Espesor (m)", "Superficie (m²)", "Unidad", "Medición"),
          [(r.street or "Sin calle", r.pavement, r.order, r.material, r.thickness, r.area, r.unit, r.quantity) for r in detail],
          (30, 30, 10, 58, 17, 20, 12, 21), {5: num, 6: num, 8: num}, "4B8CA9")
    surfaces = sorted(m.surfaces, key=lambda r: (not r.street, r.street.casefold(), r.pavement.casefold()))
    sheet("Superficies", "Superficies y secciones",
          "Control de superficies confirmadas. Sin sección: no se calculan capas. El volumen geométrico incluye todas las capas con espesor.",
          ("Calle", "Pavimento", "Recintos", "Superficie (m²)", "Explanada", "Espesor total (m)", "Volumen geométrico (m³)", "Estado"),
          [(r.street or "Sin calle", r.pavement, r.count, r.area, r.subgrade or None, r.thickness, r.volume,
            "Sin sección" if r.thickness is None else "Definida") for r in surfaces],
          (30, 34, 12, 20, 15, 20, 24, 21), {4: num, 6: num, 7: num}, "4B8CA9")
    totals = sorted((r for r in m.materials if r.scope == "Proyecto"), key=lambda r: (r.unit == "m", r.material.casefold(), r.unit))
    sheet("Total proyecto", "Resumen general de materiales",
          "Total de todas las calles y recintos sin calle. Los bordillos se incluyen únicamente en este resumen, en metros lineales.",
          ("Material / partida", "Unidad", "Medición"),
          [(r.material, r.unit, r.quantity) for r in totals],
          (78, 13, 30), {3: num}, dark)
    path = Path(path)
    wb.save(path)
    wb.close()
    return path
