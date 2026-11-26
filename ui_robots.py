"""
BeePower Stok Takip Sistemi - Robot Yönetim Paneli
"""
from __future__ import annotations


from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QLineEdit,
    QDialog, QFormLayout, QTextEdit, QMessageBox, QFrame,
)
from PyQt6.QtCore import Qt, pyqtSignal

import database as db
from i18n import t


class RobotDialog(QDialog):
    """Add / Edit robot dialog."""

    def __init__(self, parent=None, robot: dict | None = None):
        super().__init__(parent)
        self.robot = robot
        self._build_ui()
        if robot:
            self._populate(robot)

    def _build_ui(self):
        self.setWindowTitle(t("robot_edit") if self.robot else t("robot_add"))
        self.setMinimumWidth(440)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        layout.setContentsMargins(24, 24, 24, 24)

        # Title
        title = QLabel(t("robot_edit") if self.robot else t("robot_add"))
        title.setObjectName("dialog_title")
        layout.addWidget(title)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(sep)

        form = QFormLayout()
        form.setSpacing(12)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        def lbl(key):
            l = QLabel(t(key))
            l.setObjectName("form_label")
            return l

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(t("robot_name_placeholder"))
        form.addRow(lbl("robot_name") , self.name_edit)

        self.model_edit = QLineEdit()
        self.model_edit.setPlaceholderText(t("robot_model_placeholder"))
        form.addRow(lbl("robot_model"), self.model_edit)

        self.serial_edit = QLineEdit()
        self.serial_edit.setPlaceholderText(t("robot_serial_placeholder"))
        form.addRow(lbl("robot_serial"), self.serial_edit)

        self.desc_edit = QTextEdit()
        self.desc_edit.setFixedHeight(80)
        form.addRow(lbl("robot_description"), self.desc_edit)

        layout.addLayout(form)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.btn_cancel = QPushButton(t("btn_cancel"))
        self.btn_cancel.setObjectName("btn_secondary")
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_save = QPushButton(t("btn_save"))
        self.btn_save.clicked.connect(self._save)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_save)
        layout.addLayout(btn_row)

    def _populate(self, robot: dict):
        self.name_edit.setText(robot.get("name", ""))
        self.model_edit.setText(robot.get("model", "") or "")
        self.serial_edit.setText(robot.get("serial_no", "") or "")
        self.desc_edit.setPlainText(robot.get("description", "") or "")

    def _save(self):
        name = self.name_edit.text().strip()
        if not name:
            QMessageBox.warning(
                self,
                t("warning_title"),
                t("field_required_named").format(field=t("robot_name")),
            )
            return
        model  = self.model_edit.text().strip() or None
        serial = self.serial_edit.text().strip() or None
        desc   = self.desc_edit.toPlainText().strip() or None

        try:
            if self.robot:
                db.update_robot(self.robot["id"], name, model, serial, desc)
            else:
                db.add_robot(name, model, serial, desc)
            self.accept()
        except Exception as e:
            QMessageBox.critical(self, t("error_title"), str(e))

    def get_data(self):
        return {
            "name":        self.name_edit.text().strip(),
            "model":       self.model_edit.text().strip(),
            "serial_no":   self.serial_edit.text().strip(),
            "description": self.desc_edit.toPlainText().strip(),
        }


class RobotsPage(QWidget):
    """Robot management page."""

    robots_changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)

        # ── Header ──────────────────────────────────────────────
        hdr = QHBoxLayout()
        title_col = QVBoxLayout()
        self._title_lbl = QLabel(t("robots_title"))
        self._title_lbl.setObjectName("page_title")
        title_col.addWidget(self._title_lbl)
        hdr.addLayout(title_col)
        hdr.addStretch()

        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("search_bar")
        self.search_edit.setPlaceholderText(t("search_placeholder"))
        self.search_edit.textChanged.connect(self._filter)
        hdr.addWidget(self.search_edit)

        self._btn_add = QPushButton(f"＋  {t('robot_add')}")
        self._btn_add.clicked.connect(self._add)
        hdr.addWidget(self._btn_add)

        layout.addLayout(hdr)

        # ── Table ────────────────────────────────────────────────
        self.table = QTableWidget()
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setColumnCount(6)
        self._set_headers()
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        layout.addWidget(self.table)

        self._all_robots = []

    def _set_headers(self):
        self.table.setHorizontalHeaderLabels([
            t("robot_name"), t("robot_model"), t("robot_serial"),
            t("robot_description"), t("robot_created"), t("actions"),
        ])

    def retranslate(self):
        self._title_lbl.setText(t("robots_title"))
        self.search_edit.setPlaceholderText(t("search_placeholder"))
        self._btn_add.setText(f"＋  {t('robot_add')}")
        self._set_headers()

    def refresh(self):
        self._all_robots = db.get_all_robots()
        self._populate(self._all_robots)
        self.robots_changed.emit()

    def _filter(self, text: str):
        q = text.lower()
        filtered = [r for r in self._all_robots if q in (r.get("name") or "").lower()
                    or q in (r.get("model") or "").lower()
                    or q in (r.get("serial_no") or "").lower()]
        self._populate(filtered)

    def _populate(self, robots: list[dict]):
        self.table.setRowCount(0)
        max_w = 0
        for robot in robots:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(robot.get("name", "")))
            self.table.setItem(row, 1, QTableWidgetItem(robot.get("model", "") or ""))
            self.table.setItem(row, 2, QTableWidgetItem(robot.get("serial_no", "") or ""))
            self.table.setItem(row, 3, QTableWidgetItem(robot.get("description", "") or ""))
            self.table.setItem(row, 4, QTableWidgetItem((robot.get("created_at", "") or "")[:10]))

            # Action buttons
            action_widget = QWidget()
            action_layout = QHBoxLayout(action_widget)
            action_layout.setContentsMargins(6, 4, 6, 4)
            action_layout.setSpacing(6)

            btn_edit = QPushButton(t("btn_edit"))
            btn_edit.setObjectName("btn_secondary")
            btn_edit.setProperty("table_action", "true")
            btn_edit.setFixedHeight(28)
            btn_edit.setMinimumWidth(btn_edit.fontMetrics().horizontalAdvance(btn_edit.text()) + 24)
            btn_edit.clicked.connect(lambda _, r=robot: self._edit(r))

            btn_del = QPushButton(t("btn_delete"))
            btn_del.setObjectName("btn_danger")
            btn_del.setProperty("table_action", "true")
            btn_del.setFixedHeight(28)
            btn_del.setMinimumWidth(btn_del.fontMetrics().horizontalAdvance(btn_del.text()) + 24)
            btn_del.clicked.connect(lambda _, r=robot: self._delete(r))

            action_layout.addWidget(btn_edit)
            action_layout.addWidget(btn_del)
            action_widget.adjustSize()
            self.table.setCellWidget(row, 5, action_widget)
            self.table.setRowHeight(row, 46)
            max_w = max(max_w, action_widget.sizeHint().width())

        header_w = self.table.horizontalHeader().fontMetrics().horizontalAdvance(t("actions")) + 28
        self.table.setColumnWidth(5, max(header_w, max_w + 8, 150))

    def _add(self):
        dlg = RobotDialog(self)
        if dlg.exec():
            self.refresh()

    def _edit(self, robot: dict):
        dlg = RobotDialog(self, robot)
        if dlg.exec():
            self.refresh()

    def _delete(self, robot: dict):
        reply = QMessageBox.question(
            self, t("confirm_title"), t("confirm_delete"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            try:
                db.delete_robot(robot["id"])
                self.refresh()
            except Exception as e:
                QMessageBox.critical(self, t("error_title"), str(e))
