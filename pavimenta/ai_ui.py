import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QFormLayout,QHBoxLayout,QLabel,QLineEdit,
                              QCheckBox,QComboBox,QPushButton,QDialogButtonBox,QTextEdit)

from .ai import DEFAULT_MODEL,FALLBACK_MODELS,normalize_model,list_models,BATCH_SIZE,target_faces,make_batches


class AIConfigDialog(QDialog):
    def __init__(self,key,model,remember,parent=None,backup=True):
        super().__init__(parent)
        self.worker=None
        self.setWindowTitle("Configurar IA · Gemini")
        self.resize(610,350)
        layout=QVBoxLayout(self)
        intro=QLabel("PAVIMENTA consultará Gemini únicamente cuando pulses «Proponer con IA».\nTu clave se introduce aquí, fuera del repositorio y del proyecto CAD.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        form=QFormLayout()
        self.key=QLineEdit(key)
        self.key.setMaxLength(512)
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Clave API de Gemini",self.key)
        self.show_key=QCheckBox("Mostrar clave")
        self.show_key.toggled.connect(lambda checked:self.key.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password))
        form.addRow("",self.show_key)
        self.model=QComboBox()
        self.model.setEditable(True)
        self.model.addItem(model or DEFAULT_MODEL)
        form.addRow("Modelo principal · imágenes de entrada, JSON de salida",self.model)
        layout.addLayout(form)
        row=QHBoxLayout()
        self.test_btn=QPushButton("Comprobar clave y consultar modelos")
        self.test_btn.clicked.connect(self.check_key)
        row.addWidget(self.test_btn)
        link=QLabel('<a href="https://aistudio.google.com/apikey" style="color:#69d6af">Obtener clave en AI Studio</a>')
        link.setOpenExternalLinks(True)
        row.addWidget(link)
        layout.addLayout(row)
        self.backup=QCheckBox("Usar modelos de respaldo si el principal no está disponible")
        self.backup.setChecked(backup)
        layout.addWidget(self.backup)
        backup_hint=QLabel("Respaldos: "+" → ".join(FALLBACK_MODELS)+". Máximo un intento por modelo y grupo.\nSolo ante fallos temporales o modelo no encontrado; no ante cuota agotada (429), permisos o clave incorrecta.")
        backup_hint.setWordWrap(True)
        layout.addWidget(backup_hint)
        self.remember=QCheckBox("Recordar clave cifrada para este usuario de Windows")
        self.remember.setChecked(bool(remember) and os.name=="nt")
        self.remember.setEnabled(os.name=="nt")
        layout.addWidget(self.remember)
        hint=QLabel("Sin «Recordar», la clave solo dura hasta cerrar la aplicación.\nLa consulta enviará vistas del plano y datos de recintos a Gemini y puede consumir cuota de tu API.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.status=QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def check_key(self):
        if not self.key.text().strip():
            self.status.setText("Introduce una clave API para comprobarla.")
            return
        from .ui import Worker
        key=self.key.text().strip()
        self.setEnabled(False)
        self.status.setText("Consultando los modelos de tu cuenta…")
        self.worker=Worker(lambda:list_models(key))
        self.worker.success.connect(self.models_loaded)
        self.worker.failure.connect(self.status.setText)
        self.worker.finished.connect(lambda:self.setEnabled(True))
        self.worker.start()

    def models_loaded(self,names):
        selected=self.model.currentText()
        self.model.clear()
        self.model.addItems(names)
        self.model.setCurrentText(selected if selected in names else names[0])
        self.status.setText(f"Clave aceptada. {len(names)} modelos disponibles; elige uno que admita imágenes y JSON.")

    def values(self):
        return self.key.text().strip(),normalize_model(self.model.currentText()),self.remember.isChecked()

    def reject(self):
        if self.worker and self.worker.isRunning():
            self.status.setText("Espera a que termine la comprobación de la clave.")
            return
        super().reject()

    def closeEvent(self,event):
        if self.worker and self.worker.isRunning():
            event.ignore()
        else:
            super().closeEvent(event)


class AIRunDialog(QDialog):
    def __init__(self,analysis,protect,notes,parent=None,backup=True):
        super().__init__(parent)
        self.setWindowTitle("Revisar dibujo y activar IA")
        self.resize(620,380)
        layout=QVBoxLayout(self)
        targets=target_faces(analysis,protect)
        batches=make_batches(targets)
        if backup:
            notice=QLabel(f"Respaldo activado: hasta {len(batches)*3} intentos totales si fallan los modelos. Los intentos pueden consumir cuota.\n"+" → ".join(FALLBACK_MODELS))
            notice.setWordWrap(True)
            layout.addWidget(notice)
        preserved=len(analysis.faces)-len(targets)
        info=QLabel(f"Se analizarán {len(targets)} recintos en {len(batches)} consultas (hasta {BATCH_SIZE} por grupo).\n"
                    f"Se conservarán {preserved} recintos confirmados." if protect else
                    f"Se analizarán {len(targets)} recintos en {len(batches)} consultas.\nTambién se podrán sustituir los materiales confirmados.")
        info.setWordWrap(True)
        layout.addWidget(info)
        limit=("Contorno global cerrado." if analysis.contour_complete else
               "El contorno global está abierto: se analizarán únicamente los recintos cerrados disponibles.")
        warning=QLabel(limit+f"\nMarcadores de extremos abiertos: {len(analysis.issue_points)}. Revisa cuáles necesitan un cierre.")
        warning.setWordWrap(True)
        layout.addWidget(warning)
        layout.addWidget(QLabel("Indicaciones opcionales para esta consulta"))
        self.notes=QTextEdit()
        self.notes.setPlainText(notes)
        self.notes.setPlaceholderText("Ej.: el anillo alrededor de la isleta es acera; conservar las zonas que he confirmado.")
        self.notes.setMaximumHeight(100)
        layout.addWidget(self.notes)
        disclosure=QLabel("Se enviarán dos vistas del plano por grupo y datos de capas, superficies y vecindad a Gemini.\nLa IA propondrá pavimentos sobre límites existentes; podrás revisarlos, deshacerlos o volver a consultar.")
        disclosure.setWordWrap(True)
        layout.addWidget(disclosure)
        self.ready=QCheckBox("He revisado los cierres de los recintos y quiero ejecutar la IA")
        layout.addWidget(self.ready)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        self.run_button=buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.run_button.setText("Ejecutar IA")
        self.run_button.setEnabled(False)
        self.ready.toggled.connect(self.run_button.setEnabled)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self):
        if self.ready.isChecked():
            super().accept()
