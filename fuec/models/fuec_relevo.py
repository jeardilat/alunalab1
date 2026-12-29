# -*- coding: utf-8 -*-
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from markupsafe import Markup, escape

from odoo import api, Command, fields, models, _
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)

COLOMBIA_TZ = ZoneInfo('America/Bogota')

# Parámetros ajustables para el guardado automático de PDFs en Chatter y clip de adjuntos
# True  -> Reemplaza el adjunto anterior con el mismo nombre al volver a imprimir (evita duplicados en el clip).
# False -> Conserva historial agregando fecha y hora (_YYYYMMDD_HHMMSS) en cada impresión.
OVERWRITE_EXISTING_PDF_ATTACHMENT = True

# Parámetro ajustable de bloqueo por vencimientos y documentos sin fecha:
# True  -> Bloquea el relevo si existe CUALQUIER documento/licencia vencido O sin fecha de vencimiento
#          en gestion.vencimientos.item o en el expediente del vehículo de reemplazo.
# False -> Solo aplica las validaciones base del modelo fuec.fuec.
BLOCK_ON_VENCIMIENTOS_EXPIRED_OR_NO_DATE = True

# Días de anticipación para mostrar alertas próximas a vencer (en amarillo) en el panel del wizard
UPCOMING_ALERT_DAYS = 30

# Causales ajustables del relevo de vehículo
RELEVO_REASON_SELECTION = [
    ('falla_mecanica', 'Falla Mecánica / Reparación en Vía (Art. 5 Res. 315/2013)'),
    ('accidente', 'Accidente / Incidente Vial'),
    ('fuerza_mayor', 'Fuerza Mayor / Caso Fortuito'),
    ('operativo', 'Relevo Operativo / Cambio de Vehículo'),
]


class FuecRelevoInherit(models.Model):
    """
    Extiende fuec.fuec para gestionar Relevos de Vehículo (Arts. 11 y 16 Res. 6652 de 2019),
    bloqueo estricto por vencimientos o documentos sin fecha y guardado automático de PDFs
    exclusivamente en el Chatter y el ícono del clip (sin duplicar en pestañas).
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
        compute='_compute_relevo_count',
    )
    is_relevo = fields.Boolean(
        string='Es FUEC de Relevo',
        compute='_compute_is_relevo',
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
    # Campo conservado únicamente por compatibilidad de actualización de vistas en Odoo.sh
    # (no se muestra en pantalla ni se escriben adjuntos en él; los PDFs van solo al Chatter y al clip).
    relevo_attachment_ids = fields.Many2many(
        comodel_name='ir.attachment',
        relation='fuec_relevo_pdf_attachment_rel',
        column1='fuec_id',
        column2='attachment_id',
        string='PDFs Guardados (Legacy)',
        copy=False,
        readonly=True,
    )

    @api.depends('replaced_fuec_id')
    def _compute_is_relevo(self):
        for rec in self:
            rec.is_relevo = bool(rec.replaced_fuec_id)

    @api.depends('relevo_ids')
    def _compute_relevo_count(self):
        for rec in self:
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
    # MOTOR COMPARTIDO DE BLOQUEO POR VENCIMIENTOS / DOCUMENTOS SIN FECHA
    # -------------------------------------------------------------------------
    @api.model
    def _collect_vehicle_vencimientos_status(self, vehicle, expediente=False):
        """
        Consulta gestion.vencimientos.item y el expediente vehicular para detectar:
        - blocking_alerts: documentos/licencias vencidos o SIN FECHA de vencimiento.
        - upcoming_alerts: documentos vigentes pero próximos a vencer (<= UPCOMING_ALERT_DAYS).
        """
        blocking_alerts = []
        upcoming_alerts = []
        if not vehicle:
            return blocking_alerts, upcoming_alerts

        def _add_unique(target_list, text):
            clean = (str(text) or '').strip()
            if clean and clean not in target_list:
                target_list.append(clean)

        today_col = datetime.now(COLOMBIA_TZ).date()
        exp = expediente or self.env['gestion.vehiculo'].sudo().search(
            [('vehicle_id', '=', vehicle.id)], limit=1
        )

        # 1. Validaciones estructurales mínimas del expediente y fechas clave
        if not exp:
            _add_unique(
                blocking_alerts,
                _('El vehículo %s no tiene Expediente Vehicular registrado.') % (vehicle.license_plate or vehicle.display_name),
            )
        else:
            if 'nearest_expiration_date' in exp._fields:
                nearest = exp.nearest_expiration_date
                if not nearest:
                    _add_unique(
                        blocking_alerts,
                        _('El expediente del vehículo %s no tiene ninguna fecha de vencimiento registrada en sus documentos.')
                        % (vehicle.license_plate or vehicle.display_name),
                    )
                elif nearest < today_col:
                    _add_unique(
                        blocking_alerts,
                        _('El vehículo %s tiene al menos un documento vencido (próximo vencimiento: %s).')
                        % (vehicle.license_plate or vehicle.display_name, nearest.strftime('%d/%m/%Y')),
                    )

            # Validar fechas de licencia del Conductor 1 y Conductor 2 (si aplica)
            if not vehicle.driver_id:
                _add_unique(blocking_alerts, _('El vehículo de reemplazo no tiene Conductor Principal asignado.'))
            elif 'driver_1_license_expiration' in exp._fields:
                lic1_exp = exp.driver_1_license_expiration
                if not lic1_exp:
                    _add_unique(
                        blocking_alerts,
                        _('Conductor Principal (%s): sin fecha de vigencia de licencia registrada.')
                        % vehicle.driver_id.name,
                    )
                elif lic1_exp < today_col:
                    _add_unique(
                        blocking_alerts,
                        _('Conductor Principal (%s): licencia vencida el %s.')
                        % (vehicle.driver_id.name, lic1_exp.strftime('%d/%m/%Y')),
                    )

            if vehicle.future_driver_id and 'driver_2_license_expiration' in exp._fields:
                lic2_exp = exp.driver_2_license_expiration
                if not lic2_exp:
                    _add_unique(
                        blocking_alerts,
                        _('Segundo Conductor (%s): sin fecha de vigencia de licencia registrada.')
                        % vehicle.future_driver_id.name,
                    )
                elif lic2_exp < today_col:
                    _add_unique(
                        blocking_alerts,
                        _('Segundo Conductor (%s): licencia vencida el %s.')
                        % (vehicle.future_driver_id.name, lic2_exp.strftime('%d/%m/%Y')),
                    )

        # 2. Revisar cada ítem en tiempo real de gestion.vencimientos.item (vehículo + conductores)
        if 'gestion.vencimientos.item' in self.env:
            Item = self.env['gestion.vencimientos.item'].sudo()
            domain_terms = []
            if exp and 'expediente_id' in Item._fields:
                domain_terms.append(('expediente_id', '=', exp.id))

            partner_ids = [p.id for p in (vehicle.driver_id, vehicle.future_driver_id) if p]
            if partner_ids and 'gestion.contacto' in self.env and 'contacto_id' in Item._fields:
                Contacto = self.env['gestion.contacto'].sudo()
                if 'partner_id' in Contacto._fields:
                    contactos = Contacto.search([('partner_id', 'in', partner_ids)])
                    if contactos:
                        domain_terms.append(('contacto_id', 'in', contactos.ids))

            if domain_terms:
                domain = ['|', domain_terms[0], domain_terms[1]] if len(domain_terms) == 2 else domain_terms
                state_field = next((f for f in ('state', 'status', 'alert_state', 'severity') if f in Item._fields), None)

                for item in Item.search(domain):
                    if 'doc_source' in Item._fields and item.doc_source == 'fuec':
                        continue

                    exp_date = getattr(item, 'expiration_date', False)
                    raw_state = str(getattr(item, state_field, '') or '').lower() if state_field else ''
                    label = item.name or getattr(item, 'subject_name', '') or _('Documento')

                    is_missing_date = not bool(exp_date)
                    is_expired = (
                        bool(exp_date and exp_date < today_col)
                        or raw_state in (
                            'expired', 'vencido', 'critical', 'critico', 'blocked',
                            'bloqueado', 'missing', 'faltante', 'sin_fecha', 'no_date',
                            'sin_documento', 'danger',
                        )
                    )
                    is_upcoming = (
                        not is_missing_date
                        and not is_expired
                        and (
                            raw_state in ('warning', 'por_vencer', 'soon', 'proximo', 'alerta', 'expiring')
                            or (exp_date and (exp_date - today_col).days <= UPCOMING_ALERT_DAYS)
                        )
                    )

                    if is_missing_date:
                        _add_unique(blocking_alerts, f'{label} (Sin fecha de vencimiento)')
                    elif is_expired:
                        date_txt = exp_date.strftime('%d/%m/%Y') if exp_date else _('Sin fecha')
                        _add_unique(blocking_alerts, f'{label} (Vencido: {date_txt})')
                    elif is_upcoming:
                        days_left = (exp_date - today_col).days
                        _add_unique(
                            upcoming_alerts,
                            f'{label} (Vence: {exp_date.strftime("%d/%m/%Y")} · {days_left} días)',
                        )

        return blocking_alerts, upcoming_alerts

    def action_activate(self):
        """
        Al activar un FUEC de Relevo:
        1) Valida vencimientos vencidos o sin fecha (cuando BLOCK_ON_VENCIMIENTOS_EXPIRED_OR_NO_DATE es True).
        2) Ejecuta TODAS las validaciones bloqueantes del FUEC original (super().action_activate()).
        3) Si supera todo y queda Activo, marca automáticamente el FUEC original como 'relevado'
           y archiva los PDFs combinados en el Chatter y clip de ambos registros.
        """
        if BLOCK_ON_VENCIMIENTOS_EXPIRED_OR_NO_DATE:
            for rec in self.filtered('replaced_fuec_id'):
                blocking_alerts, _upcoming = self._collect_vehicle_vencimientos_status(
                    rec.vehicle_id, rec.expediente_id
                )
                if blocking_alerts:
                    plate = rec.vehicle_id.license_plate if rec.vehicle_id else (rec.license_plate or '')
                    details = '\n• '.join(blocking_alerts)
                    raise ValidationError(
                        _('RELEVO BLOQUEADO: El vehículo %(plate)s presenta vencimientos o documentos sin fecha:\n\n• %(details)s') % {
                            'plate': plate,
                            'details': details,
                        }
                    )

        res = super().action_activate()
        if self.env.context.get('skip_relevo_orig_sync'):
            return res

        for rec in self:
            orig = rec.replaced_fuec_id
            if not orig or orig.state != 'active':
                continue
            orig.write({'state': 'relevado'})
            docs = rec._get_relevo_package_docs()
            rec._save_combined_relevo_pdf_attachment(docs)

            orig_num = orig.generated_fuec_number or orig.name
            rel_num = rec.generated_fuec_number or rec.name
            rel_plate = rec.vehicle_id.license_plate if rec.vehicle_id else '—'
            orig.message_post(
                body=Markup(
                    '<p><strong>🔁 FUEC RELEVADO AL ACTIVAR RELEVO</strong><br/>'
                    'FUEC de Relevo activado: <b>%(rel_num)s</b> (Vehículo reemplazo: <b>%(rel_plate)s</b>).</p>'
                ) % {'rel_num': escape(rel_num), 'rel_plate': escape(rel_plate)},
                subtype_xmlid='mail.mt_note',
            )
            rec.message_post(
                body=Markup(
                    '<p><strong>🔁 RELEVO ACTIVADO</strong><br/>'
                    'El FUEC Original <b>%(orig_num)s</b> pasó automáticamente a estado <b>Relevado</b>.</p>'
                ) % {'orig_num': escape(orig_num)},
                subtype_xmlid='mail.mt_note',
            )
        return res

    # -------------------------------------------------------------------------
    # HELPERS DE ADJUNTOS PDF VIA message_post (SOLO CHATTER + ICONO CLIP)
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
        Los archivos quedan exclusivamente en:
        1) El ícono del clip (Adjuntos) del registro FUEC.
        2) La nota directa en el historial del Chatter.
        (Se omite intencionalmente cualquier guardado duplicado en la pestaña Relevos.)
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
        return msg.attachment_ids.sudo() if msg else self.env['ir.attachment']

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
    # ACCIONES DE BOTONES EN PANTALLA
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
        """
        Método conservado por compatibilidad durante actualizaciones automáticas en Odoo.sh
        (evita ParseError en vistas previas de BD antes de cargar fuec_relevo_views.xml).
        """
        self.ensure_one()
        docs = self._get_relevo_package_docs()
        self._save_combined_relevo_pdf_attachment(docs)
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
    """
    Ventana emergente (modal) dentro del FUEC inicial para emitir un FUEC de Relevo en 1 paso,
    con panel en vivo de vencimientos/alertas y bloqueo estricto cuando el vehículo de reemplazo
    tiene documentos vencidos, documentos sin fecha, mantenimiento bloqueante o incumple requisitos.
    """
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
        help='Si está activo, exige que el vehículo de reemplazo no tenga vencimientos ni documentos sin fecha '
             'y pasa el FUEC original a estado Relevado. Si lo desactivas, solo crea un borrador sin relevar todavía.',
    )

    # Panel en vivo de vencimientos, alertas y aptitud del vehículo de reemplazo
    compliance_state = fields.Selection(
        selection=[
            ('none', 'Sin evaluar'),
            ('ok', 'Apto para Relevo'),
            ('warning', 'Apto con Alertas Próximas'),
            ('blocked', 'Bloqueado — No Cumple Requisitos'),
        ],
        string='Estado de Aptitud',
        compute='_compute_replacement_compliance',
    )
    compliance_is_blocked = fields.Boolean(
        string='Vehículo Bloqueado para Relevo',
        compute='_compute_replacement_compliance',
    )
    compliance_summary_html = fields.Html(
        string='Verificación de Vencimientos y Alertas',
        compute='_compute_replacement_compliance',
        sanitize=False,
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

    # -------------------------------------------------------------------------
    # MOTOR EN VIVO Y BLOQUEANTE DE VALIDACIONES DEL VEHÍCULO DE REEMPLAZO
    # -------------------------------------------------------------------------
    def _build_simulated_relevo_fuec(self):
        """
        Construye en memoria (sin tocar PostgreSQL ni consumir consecutivos) un registro fuec.fuec
        en estado 'active' para evaluar las mismas reglas que bloquean al FUEC original.
        """
        self.ensure_one()
        Fuec = self.env['fuec.fuec']
        orig = self.original_fuec_id
        today_col = datetime.now(COLOMBIA_TZ).date()
        exp = self.env['gestion.vehiculo'].sudo().search(
            [('vehicle_id', '=', self.replacement_vehicle_id.id)], limit=1
        ) if self.replacement_vehicle_id else self.env['gestion.vehiculo']

        raw_vals = {
            'state': 'active',
            'contrato_id': orig.contrato_id.id if orig and orig.contrato_id else False,
            'contract_type_id': orig.contract_type_id.id if orig and getattr(orig, 'contract_type_id', False) else False,
            'partner_id': orig.partner_id.id if orig and getattr(orig, 'partner_id', False) else False,
            'vehicle_id': self.replacement_vehicle_id.id if self.replacement_vehicle_id else False,
            'expediente_id': exp.id if exp else False,
            'driver_1_id': self.replacement_vehicle_id.driver_id.id if self.replacement_vehicle_id and self.replacement_vehicle_id.driver_id else False,
            'driver_2_id': self.replacement_vehicle_id.future_driver_id.id if self.replacement_vehicle_id and self.replacement_vehicle_id.future_driver_id else False,
            'issue_date': self.issue_date or today_col,
            'expiration_date': self.expiration_date or self.issue_date or today_col,
            'company_id': orig.company_id.id if orig and getattr(orig, 'company_id', False) else self.env.company.id,
            'origin_destination': orig.origin_destination if orig and getattr(orig, 'origin_destination', False) else '',
            'replaced_fuec_id': orig.id if orig else False,
            'approved_expired_fuec': False,
        }
        valid_vals = {k: v for k, v in raw_vals.items() if k in Fuec._fields}
        return Fuec.new(valid_vals)

    def _evaluate_replacement_compliance(self):
        """
        Ejecuta TODAS las validaciones bloqueantes sobre el vehículo de reemplazo:
        1) Reglas del FUEC original (fechas, expediente, documentos, licencias, preoperacional, escolar y mantenimiento).
        2) Vencimientos vencidos O documentos sin fecha de vencimiento (tablero gestion.vencimientos.item y expediente).
        Devuelve dict: {'blocking': [...], 'upcoming_alerts': [...]}.
        """
        self.ensure_one()
        blocking = []

        def _add_reason(msg):
            clean = (str(msg) or '').strip()
            if clean and clean not in blocking:
                blocking.append(clean)

        if not self.replacement_vehicle_id:
            return {'blocking': [], 'upcoming_alerts': []}

        orig = self.original_fuec_id
        if orig and self.replacement_vehicle_id == orig.vehicle_id:
            _add_reason(_('El Vehículo de Reemplazo debe ser diferente al vehículo del FUEC original.'))
        if self.issue_date and self.expiration_date and self.expiration_date < self.issue_date:
            _add_reason(_('La fecha de vencimiento del relevo no puede ser anterior a la fecha de expedición.'))

        sim = self._build_simulated_relevo_fuec()

        # 1. Validación de fechas del FUEC original
        if hasattr(sim, '_check_fuec_dates'):
            try:
                sim._check_fuec_dates()
            except (ValidationError, UserError) as exc:
                _add_reason(exc.args[0] if exc.args else str(exc))

        # 2. Validación principal de vehículo, expediente, documentos, licencias y preoperacional
        if hasattr(sim, '_validate_vehicle_and_documents'):
            try:
                sim._validate_vehicle_and_documents()
            except (ValidationError, UserError) as exc:
                _add_reason(exc.args[0] if exc.args else str(exc))

        # 3. Validación de Adulto Acompañante en contratos Escolares
        if hasattr(sim, '_validate_escolar_companion'):
            try:
                sim._validate_escolar_companion()
            except (ValidationError, UserError) as exc:
                _add_reason(exc.args[0] if exc.args else str(exc))

        # 4. Cadena completa de _check_vehicle_and_documents (incluye mantenimiento y otras herencias)
        if hasattr(sim, '_check_vehicle_and_documents'):
            try:
                sim._check_vehicle_and_documents()
            except (ValidationError, UserError) as exc:
                _add_reason(exc.args[0] if exc.args else str(exc))

        # 5. Revisión directa de órdenes de mantenimiento bloqueantes activas
        if 'gestion.vehiculo.mantenimiento' in self.env and sim.expediente_id:
            Mnt = self.env['gestion.vehiculo.mantenimiento'].sudo()
            open_orders = Mnt.search([
                ('expediente_id', '=', sim.expediente_id.id),
                ('state', 'in', ('en_taller', 'pendiente_rtm')),
            ], limit=3)
            for order in open_orders:
                _add_reason(
                    _('Mantenimiento bloqueante activo: orden %(name)s en estado %(state)s.') % {
                        'name': order.name or order.id,
                        'state': order.state,
                    }
                )

        # 6. Revisión estricta de vencimientos vencidos y documentos SIN FECHA (ahora SIEMPRE bloquean)
        venc_blocking, upcoming_alerts = self.env['fuec.fuec']._collect_vehicle_vencimientos_status(
            self.replacement_vehicle_id, sim.expediente_id
        )
        if BLOCK_ON_VENCIMIENTOS_EXPIRED_OR_NO_DATE:
            for item_txt in venc_blocking:
                _add_reason(item_txt)

        return {
            'blocking': blocking,
            'upcoming_alerts': upcoming_alerts,
        }

    @api.depends('replacement_vehicle_id', 'issue_date', 'expiration_date', 'auto_activate')
    def _compute_replacement_compliance(self):
        for rec in self:
            if not rec.replacement_vehicle_id:
                rec.compliance_state = 'none'
                rec.compliance_is_blocked = False
                rec.compliance_summary_html = Markup(
                    '<div class="alert alert-light border mb-0">'
                    'Selecciona un <strong>Vehículo de Reemplazo</strong> para verificar en vivo sus documentos, '
                    'fechas de vigencia, mantenimiento, preoperacional y alertas de vencimientos.'
                    '</div>'
                )
                continue

            result = rec._evaluate_replacement_compliance()
            blocking = result['blocking']
            upcoming_alerts = result['upcoming_alerts']
            plate = rec.replacement_vehicle_id.license_plate or rec.replacement_vehicle_id.display_name

            blocks_html = Markup('')
            if blocking:
                items = Markup('').join(
                    Markup('<li class="mb-1" style="white-space: pre-line;">%s</li>') % escape(msg)
                    for msg in blocking
                )
                blocks_html = Markup(
                    '<div class="mt-2"><strong>Motivos de bloqueo (documentos vencidos, sin fecha o requisitos incumplidos):</strong>'
                    '<ul class="mb-1 ps-3">%s</ul></div>'
                ) % items

            upcoming_html = Markup('')
            if upcoming_alerts:
                items = Markup('').join(Markup('<li>%s</li>') % escape(a) for a in upcoming_alerts)
                upcoming_html = Markup(
                    '<div class="mt-2"><strong>Alertas próximas a vencer (≤ %d días):</strong>'
                    '<ul class="mb-0 ps-3">%s</ul></div>'
                ) % (UPCOMING_ALERT_DAYS, items)

            draft_note = Markup('')
            if not rec.auto_activate:
                draft_note = Markup(
                    '<div class="mt-2 small text-muted">'
                    '<em>Nota: "Activar FUEC de Relevo Inmediatamente" está desactivado; se creará solo un borrador '
                    'y el FUEC original permanecerá Activo hasta que el vehículo cumpla los requisitos y actives el relevo.</em></div>'
                )

            if blocking:
                rec.compliance_state = 'blocked'
                rec.compliance_is_blocked = True
                rec.compliance_summary_html = Markup(
                    '<div class="alert alert-danger mb-0" role="alert">'
                    '<strong>⛔ VEHÍCULO %(plate)s BLOQUEADO — NO APTO PARA RELEVO</strong>'
                    '%(blocks)s%(upcoming)s%(draft)s'
                    '</div>'
                ) % {
                    'plate': escape(plate),
                    'blocks': blocks_html,
                    'upcoming': upcoming_html,
                    'draft': draft_note,
                }
            elif upcoming_alerts:
                rec.compliance_state = 'warning'
                rec.compliance_is_blocked = False
                rec.compliance_summary_html = Markup(
                    '<div class="alert alert-warning mb-0" role="alert">'
                    '<strong>⚠️ VEHÍCULO %(plate)s APTO CON ALERTAS PRÓXIMAS A VENCER</strong>'
                    '%(upcoming)s%(draft)s'
                    '</div>'
                ) % {
                    'plate': escape(plate),
                    'upcoming': upcoming_html,
                    'draft': draft_note,
                }
            else:
                rec.compliance_state = 'ok'
                rec.compliance_is_blocked = False
                rec.compliance_summary_html = Markup(
                    '<div class="alert alert-success mb-0" role="alert">'
                    '<strong>✅ VEHÍCULO %(plate)s APTO PARA RELEVO</strong> — '
                    'Cumple todas las validaciones y tiene todos sus documentos vigentes al día.'
                    '%(draft)s'
                    '</div>'
                ) % {
                    'plate': escape(plate),
                    'draft': draft_note,
                }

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
        Ejecuta el flujo de relevo de forma atómica y segura:
        - Si auto_activate está ACTIVADO (relevo real):
          1) Bloquea con ValidationError si existe cualquier documento vencido, sin fecha o requisito incumplido.
          2) Crea el nuevo FUEC de Relevo (sin heredar aprobaciones de vencidos), lo activa, pasa el FUEC
             original a 'relevado', crea la orden correctiva opcional y archiva los PDFs solo en Chatter y clip.
        - Si auto_activate está DESACTIVADO:
          Solo guarda el FUEC de Relevo en Borrador sin relevar ni bloquear todavía al FUEC original.
        """
        self.ensure_one()
        orig = self.original_fuec_id
        if orig.state != 'active':
            raise UserError(_('Solo se puede generar un relevo sobre un FUEC en estado Activo.'))
        if self.replacement_vehicle_id == orig.vehicle_id:
            raise ValidationError(_('El Vehículo de Reemplazo debe ser diferente al vehículo del FUEC original.'))
        if self.expiration_date < self.issue_date:
            raise ValidationError(_('La fecha de vencimiento del relevo no puede ser anterior a la fecha de expedición.'))

        # Bloqueo estricto cuando se va a activar el relevo inmediatamente
        if self.auto_activate:
            evaluation = self._evaluate_replacement_compliance()
            if evaluation['blocking']:
                plate = self.replacement_vehicle_id.license_plate or self.replacement_vehicle_id.display_name
                details = '\n• '.join(evaluation['blocking'])
                raise ValidationError(
                    _('RELEVO BLOQUEADO: El vehículo de reemplazo %(plate)s no cumple los requisitos obligatorios '
                      'o tiene documentos vencidos / sin fecha:\n\n• %(details)s') % {
                        'plate': plate,
                        'details': details,
                    }
                )

        reason_label = dict(RELEVO_REASON_SELECTION).get(self.relevo_reason_type, '')
        loc_txt = f' · Lugar: {self.roadside_location.strip()}' if (self.roadside_location or '').strip() else ''
        full_reason = f'[{reason_label}]{loc_txt}\n{(self.relevo_reason or "").strip()}'
        now_dt = fields.Datetime.now()

        # 1. Crear el nuevo FUEC de Relevo heredando datos contractuales (sin heredar aprobaciones de vencidos)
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
        if 'approved_expired_fuec' in orig._fields:
            default_vals['approved_expired_fuec'] = False
        relevo = orig.copy(default=default_vals)

        # Si NO se activa inmediatamente, queda en Borrador sin relevar todavía el FUEC original
        if not self.auto_activate:
            rel_num = relevo.generated_fuec_number or relevo.name
            orig_num = orig.generated_fuec_number or orig.name
            relevo.message_post(
                body=Markup(
                    '<p><strong>📝 Borrador de FUEC de Relevo creado</strong><br/>'
                    'Asociado al FUEC Original <b>%(orig_num)s</b> (aún Activo). '
                    'Al pulsar <b>Activar</b> se validarán todos los requisitos y se completará el relevo.</p>'
                ) % {'orig_num': escape(orig_num)},
                subtype_xmlid='mail.mt_note',
            )
            return {
                'type': 'ir.actions.act_window',
                'name': _('Borrador FUEC de Relevo · %s') % rel_num,
                'res_model': 'fuec.fuec',
                'res_id': relevo.id,
                'view_mode': 'form',
                'target': 'current',
            }

        # 2. Activar el FUEC de Relevo (ejecuta toda la cadena ORM real de activación)
        relevo.with_context(skip_relevo_orig_sync=True).action_activate()

        # 3. Pasar el FUEC original a estado 'relevado' (solo tras activación exitosa del reemplazo)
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

        # 5. Renderizar PDFs (paquete combinado + individual del relevo) para adjuntarlos solo en Chatter y clip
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

        # 6. Trazabilidad en Chatter + adjuntos en el clip (sin duplicar en pestaña Relevos)
        orig_num = orig.generated_fuec_number or orig.name
        rel_num = relevo.generated_fuec_number or relevo.name
        orig_plate = orig.vehicle_id.license_plate if orig.vehicle_id else '—'
        rel_plate = relevo.vehicle_id.license_plate if relevo.vehicle_id else '—'
        mnt_note = Markup('<br/>Orden correctiva generada: <b>%s</b> (vehículo bloqueado en taller).') % escape(mnt_order.name) if mnt_order else ''

        orig_body = Markup(
            '<p><strong>🔁 FUEC RELEVADO (Arts. 11 y 16 Res. 6652 de 2019)</strong><br/>'
            'Nuevo FUEC de Relevo: <b>%(rel_num)s</b> (Vehículo reemplazo: <b>%(rel_plate)s</b>)<br/>'
            'Motivo: %(reason)s%(mnt)s<br/>'
            'Los PDFs del relevo quedaron adjuntos en esta nota del Chatter y en el ícono de adjuntos (clip).</p>'
        ) % {
            'rel_num': escape(rel_num),
            'rel_plate': escape(rel_plate),
            'reason': escape(full_reason),
            'mnt': mnt_note,
        }
        orig._post_pdf_attachments_to_chatter(
            files_list=orig_files,
            body_html=orig_body,
        )

        rel_body = Markup(
            '<p><strong>🔁 FUEC DE RELEVO EMITIDO</strong><br/>'
            'Releva al FUEC Original: <b>%(orig_num)s</b> (Vehículo original: <b>%(orig_plate)s</b>)<br/>'
            'Motivo: %(reason)s<br/>'
            'Los PDFs quedaron adjuntos en esta nota del Chatter y en el ícono de adjuntos (clip). '
            'Usa <b>Imprimir Relevo + Original (PDF)</b> para descargar ambos en un solo archivo.</p>'
        ) % {
            'orig_num': escape(orig_num),
            'orig_plate': escape(orig_plate),
            'reason': escape(full_reason),
        }
        relevo._post_pdf_attachments_to_chatter(
            files_list=rel_files,
            body_html=rel_body,
        )

        return {
            'type': 'ir.actions.act_window',
            'name': _('FUEC de Relevo · %s') % rel_num,
            'res_model': 'fuec.fuec',
            'res_id': relevo.id,
            'view_mode': 'form',
            'target': 'current',
        }
