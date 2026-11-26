"""
BeePower Stok Takip Sistemi - Sorunlu Modüller Paneli
Problematic Modules view grouped by category
"""
from __future__ import annotations

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QGridLayout,
    QSizePolicy,
)
from PyQt6.QtCore import Qt

import database as db
from i18n import t
from styles import COLORS


class ProblematicPage(QWidget):
    """Displays problematic (faulty) modules grouped by category."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(18)

        # ── Header ──────────────────────────────────────────────
        hdr = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(4)
        self._title_lbl = QLabel(t("prob_title"))
        self._title_lbl.setObjectName("page_title")
        self._sub_lbl = QLabel(t("prob_subtitle"))
        self._sub_lbl.setObjectName("page_subtitle")
        title_col.addWidget(self._title_lbl)
        title_col.addWidget(self._sub_lbl)
        hdr.addLayout(title_col)
        hdr.addStretch()

        self._total_badge = QLabel()
        self._total_badge.setObjectName("badge_faulty")
        self._total_badge.setStyleSheet(
            f"background-color: {COLORS['bg_card']}; color: {COLORS['status_faulty']}; "
            f"border: 1px solid {COLORS['status_faulty']}; border-radius: 12px; "
            f"padding: 6px 14px; font-size: 13px; font-weight: 700;"
        )
        hdr.addWidget(self._total_badge)

        self._btn_refresh = QPushButton(f"↻  {t('btn_refresh')}")
        self._btn_refresh.setObjectName("btn_secondary")
        self._btn_refresh.clicked.connect(self.refresh)
        hdr.addWidget(self._btn_refresh)

        layout.addLayout(hdr)

        # ── Category breakdown cards ────────────────────────────
        self._cat_section_lbl = QLabel(t("prob_categories"))
        self._cat_section_lbl.setStyleSheet(
            f"font-size: 15px; font-weight: 600; color: {COLORS['text_primary']};"
        )
        layout.addWidget(self._cat_section_lbl)

        self._cat_grid = QGridLayout()
        self._cat_grid.setSpacing(12)
        layout.addLayout(self._cat_grid)

        # ── Detailed faulty modules table ───────────────────────
        self._details_lbl = QLabel(t("prob_details"))
        self._details_lbl.setStyleSheet(
            f"font-size: 15px; font-weight: 600; color: {COLORS['text_primary']};"
        )
        layout.addWidget(self._details_lbl)

        self.table = QTableWidget()
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setColumnCount(7)
        self._set_headers()
        hdr_v = self.table.horizontalHeader()
        hdr_v.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        hdr_v.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr_v.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr_v.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table, 1)

    def _set_headers(self):
        self.table.setHorizontalHeaderLabels([
            t("inv_module_id"),
            t("inv_name"),
            t("inv_category"),
            t("inv_quantity"),
            t("inv_supplier"),
            t("inv_description"),
            t("updated_at"),
        ])

    def _clear_grid(self):
        while self._cat_grid.count():
            item = self._cat_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _make_category_card(self, text: str, count: int) -> QWidget:
        card = QWidget()
        card.setObjectName("stat_card")
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        cl = QHBoxLayout(card)
        cl.setContentsMargins(16, 12, 16, 12)
        cl.setSpacing(12)

        lbl = QLabel(text)
        lbl.setStyleSheet(
            f"color: {COLORS['text_primary']}; font-size: 13px; font-weight: 600;"
        )
        lbl.setWordWrap(True)

        cnt_lbl = QLabel(str(count))
        cnt_lbl.setStyleSheet(
            f"color: {COLORS['status_faulty']}; font-size: 20px; font-weight: 700;"
        )
        cnt_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        cl.addWidget(lbl, 1)
        cl.addWidget(cnt_lbl)
        return card

    def refresh(self):
        summary = db.get_problematic_modules_summary()
        total = summary["total_faulty"]
        by_category = summary["by_category"]
        items = summary["items"]

        self._total_badge.setText(f"{t('prob_total')}: {total}")

        self._clear_grid()
        if not by_category:
            empty_card = QWidget()
            empty_card.setObjectName("stat_card")
            el = QHBoxLayout(empty_card)
            el.setContentsMargins(16, 14, 16, 14)
            empty_lbl = QLabel(t("prob_empty"))
            empty_lbl.setStyleSheet(
                f"color: {COLORS['text_secondary']}; font-size: 13px;"
            )
            el.addWidget(empty_lbl)
            self._cat_grid.addWidget(empty_card, 0, 0, 1, 3)
        else:
            cols = 3
            for idx, entry in enumerate(by_category):
                cat_name = entry.get("category_name") or t("prob_uncategorized")
                count = entry.get("faulty_count", 0)
                card_text = f"{cat_name}: {count} {t('prob_faulty_unit')}"
                card = self._make_category_card(card_text, count)
                self._cat_grid.addWidget(card, idx // cols, idx % cols)

        self.table.setRowCount(0)
        for item in items:
            row = self.table.rowCount()
            self.table.insertRow(row)
            vals = [
                item.get("module_id") or "",
                item.get("name") or "",
                item.get("category_name") or t("prob_uncategorized"),
                str(item.get("quantity", 0)),
                item.get("supplier") or "",
                item.get("description") or "",
                (item.get("updated_at") or "")[:16],
            ]
            for col, val in enumerate(vals):
                self.table.setItem(row, col, QTableWidgetItem(val))
            self.table.setRowHeight(row, 40)

    def retranslate(self):
        self._title_lbl.setText(t("prob_title"))
        self._sub_lbl.setText(t("prob_subtitle"))
        self._btn_refresh.setText(f"↻  {t('btn_refresh')}")
        self._cat_section_lbl.setText(t("prob_categories"))
        self._details_lbl.setText(t("prob_details"))
        self._set_headers()
