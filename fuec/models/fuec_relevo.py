# -*- coding: utf-8 -*-
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from markupsafe import Markup, escape

from odoo import api, Command, fields, models, _
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)

COLOMBIA_TZ = ZoneInfo('America/Bogota')

# Parámetros ajustables para el guardado automático de PDFs en adjuntos y Chatter
# True  -> Reemplaza el adjunto anterior con el mismo nombre al volver a imprimir (evita duplicados en el clip).
# False -> Conserva historial agregando fecha y hora (_YYYYMMDD_HHMMSS) en cada impresión.
OVERWRITE_EXISTING_PDF_ATTACHMENT = True

# Causales ajustables del relevo de vehículo
RELEVO_REASON_SELECTION = [
    ('falla_mecanica', 'Falla Mecánica / Reparación en Vía (Art. 5 Res. 315/2013)'),
    ('accidente', 'Accidente / Incidente Vial'),
    ('fuerza_mayor', 'Fuerza Mayor / Caso Fortuito'),
    ('operativo', 'Relevo Operativo / Cambio de Vehículo'),
]


class FuecRelevoInherit(models.Model):
    """
    Extiende fuec.fuec para gestionar Relevos de Vehículo (Arts. 11 y 16 Res. 6652 de 2019)
    y guardado automático de PDFs (individual y combinado Relevo + Original) en los adjuntos
    de la plataforma (clip del Chatter + nota visible en el historial + pestaña Relevos y PDFs).
    """
    _inherit = 'fuec.fuec'

    state = fields.Selection(
        selection_add=[('relevado', 'Relevado')],
        ondelete={'relevado': 'set default'},
    )

    replaced_fuec_id = fields.Many2one(
        comodel_name='fuec.fuec',
        string='FUEC Original Relevado',
        readonly=True,
        copy=False,
        tracking=True,
        ondelete='restrict',
        help='Extracto original del vehículo averiado o relevado que debe exhibirse junto con este FUEC en vía.',
    )
    relevo_ids = fields.One2many(
        comodel_name='fuec.fuec',
        inverse_name='replaced_fuec_id',
        string='FUECs de Relevo Generados',
        readonly=True,
    )
    relevo_count = fields.Integer(
        string='Relevos',
        compute='_compute_relevo_info',
    )
    is_relevo = fields.Boolean(
        string='Es FUEC de Relevo',
        compute='_compute_relevo_info',
        store=True,
    )
    relevo_reason = fields.Text(
        string='Motivo del Relevo',
        copy=False,
        tracking=True,
    )
    relevo_date = fields.Datetime(
        string='Fecha/Hora del Relevo',
        readonly=True,
        copy=False,
        tracking=True,
    )
    relevo_attachment_ids = fields.Many2many(
        comodel_name='ir.attachment',
        relation='fuec_relevo_pdf_attachment_rel',
        column1='fuec_id',
        column2='attachment_id',
        string='PDFs Guardados (Relevo y Original)',
        copy=False,
        readonly=True,
    )

    @api.depends('replaced_fuec_id', 'relevo_ids')
    def _compute_relevo_info(self):
        for rec in self:
            rec.is_relevo = bool(rec.replaced_fuec_id)
            rec.relevo_count = len(rec.relevo_ids)

    # -------------------------------------------------------------------------
    # PROTECCIÓN DE RESTRICCIONES PARA FUEC EN ESTADO 'relevado'
    # -------------------------------------------------------------------------
    def _check_fuec_dates(self):
        to_check = self.filtered(lambda r: r.state != 'relevado')
        if to_check:
            return super(FuecRelevoInherit, to_check)._check_fuec_dates()

    def _check_vehicle_and_documents(self):
        to_check = self.filtered(lambda r: r.state != 'relevado')
        if to_check:
            return super(FuecRelevoInherit, to_check)._check_vehicle_and_documents()

    # -------------------------------------------------------------------------
    # HELPERS DE ADJUNTOS PDF VIA message_post (COMPATIBLE CON ODOO 19 Y 20)
    # -------------------------------------------------------------------------
    def _sanitize_pdf_code(self):
        """Devuelve un código limpio sin espacios ni barras para construir el nombre del archivo PDF."""
        self.ensure_one()
        raw = (self.generated_fuec_number or self.name or str(self.id)).strip()
        return raw.replace('/', '_').replace('\\', '_').replace(' ', '_')

    def _prepare_attachment_filename(self, filename):
        """Agrega fecha/hora si OVERWRITE_EXISTING_PDF_ATTACHMENT es False."""
        if OVERWRITE_EXISTING_PDF_ATTACHMENT:
            return filename
        stamp = datetime.now(COLOMBIA_TZ).strftime('%Y%m%d_%H%M%S')
        if filename.lower().endswith('.pdf'):
            return f"{filename[:-4]}_{stamp}.pdf"
        return f"{filename}_{stamp}.pdf"

    def _post_pdf_attachments_to_chatter(self, files_list, body_html, link_in_relevo_tab=False):
        """
        Guarda uno o varios PDFs usando message_post(attachments=[(nombre, bytes)]).
        Delega la creación de ir.attachment al motor nativo de mail.thread (evitando
        incompatibilidades de datas/raw en Odoo 20), dejando el PDF visible en:
        1) El ícono del clip (Adjuntos) del FUEC.
        2) Una nota directa en el historial del Chatter.
        3) La pestaña Relevos y PDFs (cuando link_in_relevo_tab=True).
        """
        self.ensure_one()
        Attachment = self.env['ir.attachment'].sudo()
        prepared_files = []

        for raw_name, pdf_bytes in files_list:
            if not pdf_bytes:
                continue
            final_name = self._prepare_attachment_filename(raw_name)

            if OVERWRITE_EXISTING_PDF_ATTACHMENT:
                old_atts = Attachment.search([
                    ('res_model', '=', 'fuec.fuec'),
                    ('res_id', '=', self.id),
                    ('name', '=', final_name),
                ])
                if old_atts:
                    if self.relevo_attachment_ids:
                        unlink_cmds = [
                            Command.unlink(att.id)
                            for att in old_atts
                            if att.id in self.relevo_attachment_ids.ids
                        ]
                        if unlink_cmds:
                            self.sudo().write({'relevo_attachment_ids': unlink_cmds})
                    old_atts.unlink()

            prepared_files.append((final_name, pdf_bytes))

        msg = self.message_post(
            body=body_html,
            attachments=prepared_files,
            subtype_xmlid='mail.mt_note',
        )

        created_atts = msg.attachment_ids.sudo() if msg else self.env['ir.attachment']
        if link_in_relevo_tab and created_atts:
            link_cmds = [
                Command.link(att.id)
                for att in created_atts
                if att.id not in self.relevo_attachment_ids.ids
            ]
            if link_cmds:
                self.sudo().write({'relevo_attachment_ids': link_cmds})

        return created_atts

    def _render_single_pdf_pair(self):
        """Renderiza el PDF individual de este FUEC y devuelve (nombre_archivo, bytes_pdf)."""
        self.ensure_one()
        Report = self.env['ir.actions.report'].sudo()
        code = self._sanitize_pdf_code()
        prefix = 'FUEC_Relevo' if self.replaced_fuec_id else 'FUEC'
        filename = f'{prefix}_{code}.pdf'
        pdf_bytes, _fmt = Report._render_qweb_pdf(
            'fuec.action_report_fuec',
            res_ids=[self.id],
        )
        return filename, pdf_bytes

    def _render_combined_pdf_pair(self, docs):
        """Renderiza el PDF combinado (Relevo + Original) y devuelve (nombre_archivo, bytes_pdf)."""
        self.ensure_one()
        Report = self.env['ir.actions.report'].sudo()
        relevo_rec = docs[0]
        original_rec = docs[-1] if len(docs) > 1 else self
        pkg_filename = (
            f'FUEC_Paquete_Relevo_{relevo_rec._sanitize_pdf_code()}'
            f'_y_Original_{original_rec._sanitize_pdf_code()}.pdf'
        )
        pkg_pdf_bytes, _fmt = Report._render_qweb_pdf(
            'fuec.action_report_fuec_relevo_package',
            res_ids=docs.ids,
        )
        return pkg_filename, pkg_pdf_bytes

    def _save_single_fuec_pdf_attachment(self):
        """Renderiza y guarda el PDF individual en el clip y en una nota del Chatter."""
        self.ensure_one()
        try:
            with self.env.cr.savepoint():
                filename, pdf_bytes = self._render_single_pdf_pair()
                body = Markup(
                    '<p><strong>📄 FUEC PDF generado y archivado</strong><br/>'
                    'Archivo guardado en adjuntos: <b>%s</b></p>'
                ) % escape(filename)
                return self._post_pdf_attachments_to_chatter(
                    files_list=[(filename, pdf_bytes)],
                    body_html=body,
                    link_in_relevo_tab=bool(self.replaced_fuec_id or self.relevo_ids),
                )
        except Exception:
            _logger.exception('No se pudo guardar en adjuntos el PDF individual del FUEC %s', self.id)
            return False

    def _save_combined_relevo_pdf_attachment(self, docs):
        """Renderiza y guarda el PDF combinado (Relevo + Original) en el clip y Chatter de ambos registros."""
        self.ensure_one()
        if not docs:
            return False
        try:
            with self.env.cr.savepoint():
                pkg_filename, pkg_pdf_bytes = self._render_combined_pdf_pair(docs)
                relevo_rec = docs[0]
                original_rec = docs[-1] if len(docs) > 1 else self
                body = Markup(
                    '<p><strong>📄 Paquete PDF (Relevo + Original) generado y archivado</strong><br/>'
                    'Archivo guardado en adjuntos: <b>%s</b></p>'
                ) % escape(pkg_filename)
                targets = (self | relevo_rec | original_rec)
                for target in targets:
                    target._post_pdf_attachments_to_chatter(
                        files_list=[(pkg_filename, pkg_pdf_bytes)],
                        body_html=body,
                        link_in_relevo_tab=True,
                    )
                return True
        except Exception:
            _logger.exception('No se pudo guardar en adjuntos el PDF combinado del FUEC %s', self.id)
            return False

    # -------------------------------------------------------------------------
    # CADENA DE RELEVO
    # -------------------------------------------------------------------------
    def _get_relevo_package_docs(self):
        """
        Devuelve el conjunto ordenado de FUECs para imprimir en un solo PDF:
        - Página 1: FUEC de Relevo vigente.
        - Página 2 (y anteriores si hubo relevo encadenado): FUEC Original relevado.
        """
        self.ensure_one()
        ordered_ids = []

        if self.replaced_fuec_id:
            cur = self
            while cur and cur.id not in ordered_ids:
                ordered_ids.append(cur.id)
                cur = cur.replaced_fuec_id
        elif self.relevo_ids:
            latest = self.relevo_ids.sorted(key=lambda r: r.id, reverse=True)[:1]
            if latest:
                ordered_ids.append(latest.id)
            ordered_ids.append(self.id)
        else:
            ordered_ids.append(self.id)

        return self.browse(ordered_ids)

    def _get_latest_relevo(self):
        """Devuelve el relevo más reciente asociado a este FUEC (útil en PDF y Portal QR)."""
        self.ensure_one()
        if not self.relevo_ids:
            return self.env['fuec.fuec']
        return self.relevo_ids.sorted(key=lambda r: r.id, reverse=True)[:1]

    # -------------------------------------------------------------------------
    # ACCIONES DE BOTONES EN PANTALLA (GUARDAN EN ADJUNTOS Y CHATTER AL IMPRIMIR)
    # -------------------------------------------------------------------------
    def action_print_fuec(self):
        """Guarda automáticamente el PDF individual en el clip y Chatter antes de descargarlo."""
        for rec in self:
            rec._save_single_fuec_pdf_attachment()
        return super().action_print_fuec()

    def action_open_relevo_wizard(self):
        """Abre la ventana emergente para generar el FUEC de Relevo desde el FUEC inicial activo."""
        self.ensure_one()
        if self.state != 'active':
            raise UserError(_('Solo puedes generar un FUEC de Relevo desde un FUEC en estado Activo.'))

        today_col = datetime.now(COLOMBIA_TZ).date()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Generar FUEC de Relevo · %s') % (self.generated_fuec_number or self.name),
            'res_model': 'fuec.relevo.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_original_fuec_id': self.id,
                'default_issue_date': today_col,
                'default_expiration_date': self.expiration_date or today_col,
            },
        }

    def action_print_relevo_package(self):
        """Botón único: guarda el PDF combinado (Relevo + Original) en el clip y Chatter y lo descarga."""
        self.ensure_one()
        docs = self._get_relevo_package_docs()
        self._save_combined_relevo_pdf_attachment(docs)
        return self.env.ref('fuec.action_report_fuec_relevo_package').report_action(docs)

    def action_save_relevo_pdfs_now(self):
        """Permite volver a generar y archivar los PDFs adjuntos en ambos registros FUEC."""
        self.ensure_one()
        if self.replaced_fuec_id:
            relevo_rec = self
            original_rec = self.replaced_fuec_id
        elif self.relevo_ids:
            relevo_rec = self._get_latest_relevo()
            original_rec = self
        else:
            raise UserError(_('Este FUEC aún no tiene un relevo asociado.'))

        docs = relevo_rec._get_relevo_package_docs()
        self._save_combined_relevo_pdf_attachment(docs)
        relevo_rec._save_single_fuec_pdf_attachment()
        return True

    def action_open_relevos(self):
        """Abre el listado o ficha de los FUECs de Relevo asociados a este extracto original."""
        self.ensure_one()
        if len(self.relevo_ids) == 1:
            return {
                'type': 'ir.actions.act_window',
                'name': _('FUEC de Relevo'),
                'res_model': 'fuec.fuec',
                'res_id': self.relevo_ids.id,
                'view_mode': 'form',
                'target': 'current',
            }
        return {
            'type': 'ir.actions.act_window',
            'name': _('Relevos del FUEC %s') % (self.generated_fuec_number or self.name),
            'res_model': 'fuec.fuec',
            'view_mode': 'list,form',
            'domain': [('replaced_fuec_id', '=', self.id)],
        }

    def action_open_original_fuec(self):
        """Salta desde un FUEC de Relevo hacia su FUEC Original relevado."""
        self.ensure_one()
        if not self.replaced_fuec_id:
            return False
        return {
            'type': 'ir.actions.act_window',
            'name': _('FUEC Original Relevado'),
            'res_model': 'fuec.fuec',
            'res_id': self.replaced_fuec_id.id,
            'view_mode': 'form',
            'target': 'current',
        }


class FuecRelevoWizard(models.TransientModel):
    """Ventana emergente (modal) dentro del FUEC inicial para emitir un FUEC de Relevo en 1 paso."""
    _name = 'fuec.relevo.wizard'
    _description = 'Asistente para Generar FUEC de Relevo'

    original_fuec_id = fields.Many2one(
        comodel_name='fuec.fuec',
        string='FUEC Original',
        required=True,
        readonly=True,
    )
    contrato_id = fields.Many2one(
        comodel_name='gestion.contrato',
        related='original_fuec_id.contrato_id',
        string='Contrato',
        readonly=True,
    )
    original_vehicle_id = fields.Many2one(
        comodel_name='fleet.vehicle',
        related='original_fuec_id.vehicle_id',
        string='Vehículo Original (Averiado / Relevado)',
        readonly=True,
    )
    replacement_vehicle_id = fields.Many2one(
        comodel_name='fleet.vehicle',
        string='Vehículo de Reemplazo',
        required=True,
        domain="[('id', '!=', original_vehicle_id)]",
        help='Selecciona el vehículo activo que asume el servicio.',
    )
    replacement_expediente_id = fields.Many2one(
        comodel_name='gestion.vehiculo',
        string='Expediente Vehículo Reemplazo',
        compute='_compute_replacement_info',
    )
    driver_1_id = fields.Many2one(
        comodel_name='res.partner',
        string='Conductor Principal (Reemplazo)',
        readonly=True,
        compute='_compute_replacement_info',
    )
    driver_2_id = fields.Many2one(
        comodel_name='res.partner',
        string='Segundo Conductor (Reemplazo)',
        readonly=True,
        compute='_compute_replacement_info',
    )
    issue_date = fields.Date(
        string='Fecha de Expedición (Relevo)',
        required=True,
        default=lambda self: datetime.now(COLOMBIA_TZ).date(),
    )
    expiration_date = fields.Date(
        string='Fecha de Vencimiento (Relevo)',
        required=True,
        help='Nunca supera el vencimiento del contrato ni el próximo documento del vehículo de reemplazo.',
    )
    relevo_reason_type = fields.Selection(
        selection=RELEVO_REASON_SELECTION,
        string='Causal del Relevo',
        required=True,
        default='falla_mecanica',
    )
    relevo_reason = fields.Text(
        string='Detalle del Motivo del Relevo',
        required=True,
        help='Describe brevemente la falla mecánica o fuerza mayor que origina el relevo.',
    )
    roadside_location = fields.Char(
        string='Lugar / Km de la Falla en Vía',
        help='Ej: Autopista Medellín-Bogotá Km 18.',
    )
    create_corrective_order = fields.Boolean(
        string='Bloquear Vehículo Averiado y Crear Orden Correctiva (Art. 5 Res. 315/2013)',
        default=True,
        help='Si el módulo de Mantenimiento está instalado, crea automáticamente la orden correctiva por falla en vía para bloquear el vehículo averiado.',
    )
    auto_activate = fields.Boolean(
        string='Activar FUEC de Relevo Inmediatamente',
        default=True,
        help='Valida documentos, preoperacional y mantenimiento del vehículo de reemplazo y deja el FUEC de Relevo Activo.',
    )

    @api.depends('replacement_vehicle_id')
    def _compute_replacement_info(self):
        Expediente = self.env['gestion.vehiculo'].sudo()
        for rec in self:
            if rec.replacement_vehicle_id:
                exp = Expediente.search([('vehicle_id', '=', rec.replacement_vehicle_id.id)], limit=1)
                rec.replacement_expediente_id = exp
                rec.driver_1_id = rec.replacement_vehicle_id.driver_id
                rec.driver_2_id = rec.replacement_vehicle_id.future_driver_id
            else:
                rec.replacement_expediente_id = False
                rec.driver_1_id = False
                rec.driver_2_id = False

    @api.onchange('replacement_vehicle_id')
    def _onchange_replacement_vehicle_id(self):
        if not self.replacement_vehicle_id:
            return
        exp = self.env['gestion.vehiculo'].sudo().search(
            [('vehicle_id', '=', self.replacement_vehicle_id.id)], limit=1
        )
        caps = []
        if self.original_fuec_id and self.original_fuec_id.expiration_date:
            caps.append(self.original_fuec_id.expiration_date)
        if self.contrato_id and self.contrato_id.date_end:
            caps.append(self.contrato_id.date_end)
        if exp and getattr(exp, 'nearest_expiration_date', False):
            caps.append(exp.nearest_expiration_date)
        if caps:
            best_cap = min(caps)
            if not self.expiration_date or self.expiration_date > best_cap:
                self.expiration_date = best_cap

    @api.onchange('relevo_reason_type')
    def _onchange_relevo_reason_type(self):
        self.create_corrective_order = self.relevo_reason_type in ('falla_mecanica', 'accidente')

    def action_confirm_relevo(self):
        """
        Ejecuta todo el flujo de relevo en una sola transacción segura:
        1) Crea el nuevo FUEC de Relevo enlazado al original.
        2) Lo activa ejecutando todas las validaciones del vehículo de reemplazo.
        3) Pasa el FUEC original a estado 'relevado'.
        4) Opcionalmente crea la orden correctiva bloqueante en Mantenimiento para el vehículo averiado.
        5) Renderiza y adjunta los PDFs en el clip, en el Chatter y en la pestaña Relevos y PDFs de ambos FUECs.
        """
        self.ensure_one()
        orig = self.original_fuec_id
        if orig.state != 'active':
            raise UserError(_('Solo se puede generar un relevo sobre un FUEC en estado Activo.'))
        if self.replacement_vehicle_id == orig.vehicle_id:
            raise ValidationError(_('El Vehículo de Reemplazo debe ser diferente al vehículo del FUEC original.'))
        if self.expiration_date < self.issue_date:
            raise ValidationError(_('La fecha de vencimiento del relevo no puede ser anterior a la fecha de expedición.'))

        reason_label = dict(RELEVO_REASON_SELECTION).get(self.relevo_reason_type, '')
        loc_txt = f' · Lugar: {self.roadside_location.strip()}' if (self.roadside_location or '').strip() else ''
        full_reason = f'[{reason_label}]{loc_txt}\n{(self.relevo_reason or "").strip()}'
        now_dt = fields.Datetime.now()

        # 1. Crear el nuevo FUEC de Relevo heredando los datos contractuales del original
        default_vals = {
            'state': 'draft',
            'service_number': 'Nuevo',
            'vehicle_id': self.replacement_vehicle_id.id,
            'issue_date': self.issue_date,
            'expiration_date': self.expiration_date,
            'replaced_fuec_id': orig.id,
            'relevo_reason': full_reason,
            'relevo_date': now_dt,
        }
        relevo = orig.copy(default=default_vals)

        # 2. Activar el FUEC de Relevo (valida documentos, preoperacional y mantenimiento del reemplazo)
        if self.auto_activate:
            relevo.action_activate()

        # 3. Pasar el FUEC original a estado 'relevado' (antes de bloquear el vehículo averiado en mantenimiento)
        orig.write({'state': 'relevado'})

        # 4. Crear orden correctiva automática si aplica y el módulo de mantenimiento está instalado
        mnt_order = False
        if (
            self.create_corrective_order
            and orig.expediente_id
            and 'gestion.vehiculo.mantenimiento' in self.env
        ):
            mnt_vals = {
                'expediente_id': orig.expediente_id.id,
                'maintenance_type': 'correctivo',
                'contracted_by': 'empresa',
                'state': 'en_taller',
                'is_roadside_repair': self.relevo_reason_type in ('falla_mecanica', 'accidente'),
                'is_puncture_only': False,
                'roadside_location': (self.roadside_location or '').strip(),
                'replacement_expediente_id': relevo.expediente_id.id if relevo.expediente_id else False,
                'linea_ids': [Command.create({
                    'system_category': 'otro',
                    'action_type': 'reparacion',
                    'description': _('Falla reportada en relevo de FUEC %(orig)s → %(rel)s: %(detail)s') % {
                        'orig': orig.generated_fuec_number or orig.name,
                        'rel': relevo.generated_fuec_number or relevo.name,
                        'detail': (self.relevo_reason or '').strip(),
                    },
                })],
                'notes': _('Orden generada automáticamente al emitir el FUEC de Relevo %s.') % (
                    relevo.generated_fuec_number or relevo.name
                ),
            }
            mnt_order = self.env['gestion.vehiculo.mantenimiento'].create(mnt_vals)

        # 5. Renderizar PDFs (paquete combinado + individual del relevo) para adjuntarlos en la misma nota del Chatter
        orig_files = []
        rel_files = []
        try:
            with self.env.cr.savepoint():
                package_docs = relevo._get_relevo_package_docs()
                pkg_pair = relevo._render_combined_pdf_pair(package_docs)
                rel_pair = relevo._render_single_pdf_pair()
                orig_files = [pkg_pair, rel_pair]
                rel_files = [pkg_pair, rel_pair]
        except Exception:
            _logger.exception('No se pudieron renderizar los PDFs iniciales del relevo %s', relevo.id)

        # 6. Trazabilidad en Chatter + adjuntos en el clip y en la pestaña Relevos y PDFs
        orig_num = orig.generated_fuec_number or orig.name
        rel_num = relevo.generated_fuec_number or relevo.name
        orig_plate = orig.vehicle_id.license_plate if orig.vehicle_id else '—'
        rel_plate = relevo.vehicle_id.license_plate if relevo.vehicle_id else '—'
        mnt_note = Markup('<br/>Orden correctiva generada: <b>%s</b> (vehículo bloqueado en taller).') % escape(mnt_order.name) if mnt_order else ''

        orig_body = Markup(
            '<p><strong>🔁 FUEC RELEVADO (Arts. 11 y 16 Res. 6652 de 2019)</strong><br/>'
            'Nuevo FUEC de Relevo: <b>%(rel_num)s</b> (Vehículo reemplazo: <b>%(rel_plate)s</b>)<br/>'
            'Motivo: %(reason)s%(mnt)s<br/>'
            'Los PDFs del relevo quedaron adjuntos en esta nota, en el clip y en la pestaña <b>Relevos y PDFs</b>.</p>'
        ) % {
            'rel_num': escape(rel_num),
            'rel_plate': escape(rel_plate),
            'reason': escape(full_reason),
            'mnt': mnt_note,
        }
        orig._post_pdf_attachments_to_chatter(
            files_list=orig_files,
            body_html=orig_body,
            link_in_relevo_tab=True,
        )

        rel_body = Markup(
            '<p><strong>🔁 FUEC DE RELEVO EMITIDO</strong><br/>'
            'Releva al FUEC Original: <b>%(orig_num)s</b> (Vehículo original: <b>%(orig_plate)s</b>)<br/>'
            'Motivo: %(reason)s<br/>'
            'Los PDFs quedaron adjuntos en esta nota y en el clip. Usa <b>Imprimir Relevo + Original (PDF)</b> para descargar ambos en un solo archivo.</p>'
        ) % {
            'orig_num': escape(orig_num),
            'orig_plate': escape(orig_plate),
            'reason': escape(full_reason),
        }
        relevo._post_pdf_attachments_to_chatter(
            files_list=rel_files,
            body_html=rel_body,
            link_in_relevo_tab=True,
        )

        return {
            'type': 'ir.actions.act_window',
            'name': _('FUEC de Relevo · %s') % rel_num,
            'res_model': 'fuec.fuec',
            'res_id': relevo.id,
            'view_mode': 'form',
            'target': 'current',
        }
