# -*- coding: utf-8 -*-
import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from markupsafe import Markup, escape

from odoo import api, Command, fields, models, _
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

# Parámetros ajustables del módulo
COLOMBIA_TZ = ZoneInfo('America/Bogota')
# Cambia a True si también deseas crear una Actividad en la agenda del supervisor cuando todo sale APTO
CREATE_ACTIVITY_ON_APTO = False
# Cambia a True si deseas que tener documentos vencidos en Vencimientos también marque el preoperacional como No Apto
BLOCK_STATE_ON_DOC_ALERTS = False


class GestionPreoperacional(models.Model):
    """Registro diario de inspección preoperacional vehicular conectado con Expediente, Contactos y Vencimientos."""
    _name = 'gestion.preoperacional'
    _description = 'Inspección Preoperacional Vehicular'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'inspection_datetime desc, id desc'

    name = fields.Char(
        string='Referencia',
        required=True,
        copy=False,
        default='Nuevo',
        tracking=True,
    )
    inspection_datetime = fields.Datetime(
        string='Fecha y Hora de Registro',
        required=True,
        default=fields.Datetime.now,
        tracking=True,
    )
    inspection_date = fields.Date(
        string='Fecha (Colombia)',
        compute='_compute_colombia_date_time',
        store=True,
    )
    inspection_time_str = fields.Char(
        string='Hora (Colombia)',
        compute='_compute_colombia_date_time',
        store=True,
    )

    # Relaciones con Vehículo, Proyecto y Supervisor
    placa_ingresada = fields.Char(string='Placa Ingresada', tracking=True)
    expediente_id = fields.Many2one(
        comodel_name='gestion.vehiculo',
        string='Expediente Vehicular',
        required=True,
        ondelete='restrict',
        tracking=True,
    )
    vehicle_id = fields.Many2one(
        comodel_name='fleet.vehicle',
        string='Vehículo (Flota)',
        related='expediente_id.vehicle_id',
        store=True,
        readonly=True,
    )
    license_plate = fields.Char(
        string='Placa',
        related='expediente_id.license_plate',
        store=True,
        readonly=True,
    )
    contrato_id = fields.Many2one(
        comodel_name='gestion.contrato',
        string='Contrato',
        related='expediente_id.contrato_id',
        store=True,
        readonly=True,
    )
    supervisor_id = fields.Many2one(
        comodel_name='res.users',
        string='Supervisor Responsable',
        related='expediente_id.supervisor_id',
        store=True,
        readonly=True,
    )

    # Identificación del Conductor por Cédula
    driver_vat_input = fields.Char(string='Cédula Ingresada', tracking=True)
    contacto_id = fields.Many2one(
        comodel_name='gestion.contacto',
        string='Conductor (Gestión Contactos)',
        ondelete='set null',
        tracking=True,
    )
    driver_partner_id = fields.Many2one(
        comodel_name='res.partner',
        string='Contacto Conductor',
        related='contacto_id.partner_id',
        store=True,
        readonly=True,
    )
    driver_name = fields.Char(
        string='Nombre del Conductor',
        compute='_compute_driver_name',
        store=True,
    )

    # Operación y Odómetro
    kilometraje = fields.Float(string='Kilometraje', digits=(12, 0), required=True, default=0.0, tracking=True)
    previous_odometer = fields.Float(string='Kilometraje Anterior', digits=(12, 0), readonly=True)
    origin = fields.Selection(
        selection=[
            ('web', 'Formulario Web Móvil'),
            ('backend', 'Registro Interno Odoo'),
        ],
        string='Origen',
        default='backend',
        readonly=True,
    )

    # Checklist de líneas
    linea_ids = fields.One2many(
        comodel_name='gestion.preoperacional.linea',
        inverse_name='preoperacional_id',
        string='Lista de Verificación',
    )

    # Resumen de resultados y cruce documental en vivo
    total_items = fields.Integer(string='Total Ítems', compute='_compute_results', store=True)
    fail_count = fields.Integer(string='Total Fallas (No Cumple)', compute='_compute_results', store=True)
    critical_fail_count = fields.Integer(string='Fallas Críticas', compute='_compute_results', store=True)
    failed_items_summary = fields.Text(string='Detalle de Fallas', compute='_compute_results', store=True)

    doc_alert_count = fields.Integer(string='Docs. Vencidos / Sin Fecha', default=0, readonly=True)
    doc_alert_summary = fields.Text(string='Advertencia Documental (Vencimientos)', readonly=True)

    state = fields.Selection(
        selection=[
            ('apto', 'Apto para Operar'),
            ('con_novedad', 'Con Novedad'),
            ('no_apto', 'No Apto (Bloqueado)'),
            ('resuelto', 'Novedad Resuelta'),
        ],
        string='Estado Operativo',
        default='apto',
        required=True,
        tracking=True,
    )
    blocks_fuec = fields.Boolean(
        string='Bloquea Generación de FUEC',
        compute='_compute_blocks_fuec',
        store=True,
    )

    # Resolución por supervisor
    resolved_by_id = fields.Many2one(comodel_name='res.users', string='Resuelto por', readonly=True, tracking=True)
    resolved_date = fields.Datetime(string='Fecha de Resolución', readonly=True, tracking=True)
    resolution_notes = fields.Text(string='Acción Correctiva / Notas del Supervisor')

    # Cierre del conductor
    observations = fields.Text(string='Observaciones del Conductor')
    driver_signature = fields.Binary(string='Firma del Conductor', attachment=True)
    company_id = fields.Many2one(
        comodel_name='res.company',
        string='Empresa',
        required=True,
        default=lambda self: self.env.company,
    )

    @api.depends('inspection_datetime')
    def _compute_colombia_date_time(self):
        """Convierte inspection_datetime (UTC) a fecha y hora exacta de Colombia (America/Bogota)."""
        for rec in self:
            if not rec.inspection_datetime:
                rec.inspection_date = False
                rec.inspection_time_str = '00:00'
                continue
            dt_utc = rec.inspection_datetime.replace(tzinfo=timezone.utc)
            dt_col = dt_utc.astimezone(COLOMBIA_TZ)
            rec.inspection_date = dt_col.date()
            rec.inspection_time_str = dt_col.strftime('%H:%M')

    @api.depends('contacto_id', 'contacto_id.name', 'expediente_id.driver_1_id')
    def _compute_driver_name(self):
        """Define el nombre visible del conductor identificado por cédula o respaldo del expediente."""
        for rec in self:
            if rec.contacto_id:
                rec.driver_name = rec.contacto_id.name
            elif rec.expediente_id.driver_1_id:
                rec.driver_name = rec.expediente_id.driver_1_id.name
            else:
                rec.driver_name = rec.driver_vat_input or _('Sin identificar')

    @api.depends('linea_ids', 'linea_ids.answer', 'linea_ids.is_critical', 'linea_ids.item_id.name', 'linea_ids.notes')
    def _compute_results(self):
        """Cuenta fallas totales, fallas críticas y construye el resumen legible de novedades."""
        for rec in self:
            lines = rec.linea_ids
            failed = lines.filtered(lambda l: l.answer == 'no_cumple')
            critical_failed = failed.filtered(lambda l: l.is_critical)

            rec.total_items = len(lines)
            rec.fail_count = len(failed)
            rec.critical_fail_count = len(critical_failed)

            if failed:
                summary_parts = []
                for line in failed:
                    tag = '[CRÍTICO] ' if line.is_critical else ''
                    note = f' — {line.notes}' if line.notes else ''
                    summary_parts.append(f'• {tag}{line.item_id.name}{note}')
                rec.failed_items_summary = '\n'.join(summary_parts)
            else:
                rec.failed_items_summary = False

    @api.depends('state')
    def _compute_blocks_fuec(self):
        """Un preoperacional en estado no_apto bloquea la generación de FUEC hasta ser resuelto."""
        for rec in self:
            rec.blocks_fuec = rec.state == 'no_apto'

    @api.model
    def _normalize_plate(self, plate_text):
        """Normaliza placas eliminando espacios, guiones y pasando a mayúsculas."""
        return ''.join(ch for ch in (plate_text or '').upper() if ch.isalnum())

    @api.model
    def _normalize_vat(self, vat_text):
        """Extrae únicamente dígitos de la cédula para comparar sin fallos por puntos o espacios."""
        return ''.join(ch for ch in (vat_text or '') if ch.isdigit())

    @api.model
    def find_active_expediente_by_plate(self, plate_text):
        """Busca un Expediente Vehicular activo por placa normalizada."""
        clean_plate = self._normalize_plate(plate_text)
        if not clean_plate:
            return self.env['gestion.vehiculo']
        Expediente = self.env['gestion.vehiculo'].sudo()
        exp = Expediente.search([('license_plate', '=ilike', clean_plate), ('state', '=', 'activo')], limit=1)
        if exp:
            return exp
        for candidate in Expediente.search([('state', '=', 'activo')]):
            if self._normalize_plate(candidate.license_plate) == clean_plate:
                return candidate
        return self.env['gestion.vehiculo']

    @api.model
    def find_active_contacto_by_vat(self, vat_text):
        """Busca un Contacto Operativo activo por número de cédula (ignorando puntos, guiones o espacios)."""
        clean_vat = self._normalize_vat(vat_text)
        if not clean_vat:
            return self.env['gestion.contacto']
        Contacto = self.env['gestion.contacto'].sudo()
        contact = Contacto.search([('vat', '=', clean_vat), ('state', '=', 'activo')], limit=1)
        if contact:
            return contact
        for candidate in Contacto.search([('state', '=', 'activo')]):
            cand_vat = self._normalize_vat(candidate.vat)
            if cand_vat and (cand_vat == clean_vat or cand_vat.startswith(clean_vat)):
                return candidate
        return self.env['gestion.contacto']

    @api.model
    def get_live_document_alerts(self, expediente, contacto=False):
        """Consulta en vivo gestion.vencimientos.item para detectar documentos vencidos o sin fecha."""
        alerts = []
        if 'gestion.vencimientos.item' not in self.env:
            return alerts
        try:
            VencItem = self.env['gestion.vencimientos.item'].sudo()
            if expediente:
                veh_red = VencItem.search([
                    ('scope', '=', 'vehiculo'),
                    ('expediente_id', '=', expediente.id),
                    ('semaphore', '=', 'rojo'),
                ])
                for item in veh_red:
                    alerts.append(f'Vehículo · {item.doc_name}: {item.status_detail}')

            if contacto:
                con_red = VencItem.search([
                    ('scope', '=', 'contacto'),
                    ('contacto_id', '=', contacto.id),
                    ('semaphore', '=', 'rojo'),
                ])
                for item in con_red:
                    alerts.append(f'Conductor · {item.doc_name}: {item.status_detail}')
        except Exception:
            _logger.exception('Error consultando alertas en vivo de gestion.vencimientos.item')
        return alerts

    @api.constrains('kilometraje')
    def _check_kilometraje(self):
        """Evita registrar valores negativos de kilometraje."""
        for rec in self:
            if rec.kilometraje < 0:
                raise ValidationError(_('El kilometraje no puede ser negativo.'))

    @api.model_create_multi
    def create(self, vals_list):
        """Asigna referencia legible, cruza vencimientos reales, calcula estado, actualiza odómetro y notifica internamente."""
        for vals in vals_list:
            expediente = self.env['gestion.vehiculo'].sudo().browse(vals.get('expediente_id'))
            if expediente.exists():
                vals.setdefault('placa_ingresada', expediente.license_plate or '')
                if expediente.vehicle_id and 'previous_odometer' not in vals:
                    vals['previous_odometer'] = expediente.vehicle_id.odometer or 0.0
                if not vals.get('name') or vals.get('name') == 'Nuevo':
                    today_col = datetime.now(COLOMBIA_TZ).strftime('%d/%m/%Y %H:%M')
                    vals['name'] = f'PRE-{expediente.license_plate or "SINPLACA"}-{today_col}'

            if not vals.get('linea_ids'):
                active_items = self.env['gestion.preoperacional.item'].sudo().search([('active', '=', True)])
                vals['linea_ids'] = [
                    Command.create({'item_id': item.id, 'answer': 'cumple'})
                    for item in active_items
                ]

        records = super().create(vals_list)
        for rec in records:
            rec._evaluate_alerts_and_state()
            rec._sync_vehicle_odometer()
            rec._notify_supervisor_in_odoo()
        return records

    def _evaluate_alerts_and_state(self):
        """Cruza las respuestas del checklist con los vencimientos reales de gestion_vencimientos."""
        for rec in self:
            doc_alerts = self.get_live_document_alerts(rec.expediente_id, rec.contacto_id)
            doc_count = len(doc_alerts)
            doc_summary = '\n'.join(f'• {a}' for a in doc_alerts) if doc_alerts else False

            if rec.critical_fail_count > 0 or (BLOCK_STATE_ON_DOC_ALERTS and doc_count > 0):
                new_state = 'no_apto'
            elif rec.fail_count > 0 or doc_count > 0:
                new_state = 'con_novedad'
            else:
                new_state = 'apto'

            rec.sudo().write({
                'doc_alert_count': doc_count,
                'doc_alert_summary': doc_summary,
                'state': new_state,
            })

    def _sync_vehicle_odometer(self):
        """Registra el nuevo kilometraje en Flota (fleet.vehicle.odometer) sin bloquear el envío ante errores secundarios."""
        Odometer = self.env['fleet.vehicle.odometer'].sudo()
        for rec in self:
            vehicle = rec.vehicle_id
            if vehicle and rec.kilometraje and rec.kilometraje > (vehicle.odometer or 0.0):
                try:
                    with self.env.cr.savepoint():
                        Odometer.create({
                            'vehicle_id': vehicle.id,
                            'value': rec.kilometraje,
                            'date': rec.inspection_date or fields.Date.context_today(self),
                        })
                except Exception:
                    _logger.exception('No se pudo actualizar fleet.vehicle.odometer para %s', vehicle.display_name)

    def _notify_supervisor_in_odoo(self):
        """
        Notifica al supervisor EXCLUSIVAMENTE dentro de Odoo (CERO correos externos)
        aislando cada canal con savepoint para que nunca interrumpa el guardado del formulario público.
        """
        Activity = self.env['mail.activity'].sudo()
        ActivityType = self.env['mail.activity.type'].sudo()
        model_id = self.env['ir.model']._get_id(self._name)
        todo_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
        if not todo_type:
            todo_type = ActivityType.search([], limit=1)
        fallback_user = self.env.ref('base.user_admin', raise_if_not_found=False)

        for rec in self:
            supervisor = rec.supervisor_id or fallback_user
            plate = rec.license_plate or rec.placa_ingresada or _('Sin placa')
            hora = rec.inspection_time_str or ''
            conductor = rec.driver_name or _('Conductor')
            has_warning = rec.state in ('no_apto', 'con_novedad') or rec.doc_alert_count > 0

            badge_label = dict(self._fields['state'].selection).get(rec.state, rec.state)
            body_lines = [
                f'<strong>Preoperacional registrado ({escape(badge_label)})</strong>',
                f'Vehículo: <b>{escape(plate)}</b> | Conductor: <b>{escape(conductor)}</b> | Hora: <b>{escape(hora)}</b> | Km: <b>{int(rec.kilometraje)}</b>',
            ]
            if rec.failed_items_summary:
                body_lines.append('<br/><b>Novedades reportadas (No Cumple):</b><br/>' + '<br/>'.join(
                    escape(line) for line in rec.failed_items_summary.splitlines()
                ))
            if rec.doc_alert_summary:
                body_lines.append('<br/><b>Advertencia documental (Vencimientos):</b><br/>' + '<br/>'.join(
                    escape(line) for line in rec.doc_alert_summary.splitlines()
                ))
            if rec.observations:
                body_lines.append(f'<br/><b>Observaciones:</b> {escape(rec.observations)}')

            html_body = Markup('<p>' + '<br/>'.join(body_lines) + '</p>')

            # 1. Nota interna en Chatter (usa author_id válido para evitar errores con public_user)
            try:
                with self.env.cr.savepoint():
                    post_kwargs = {
                        'body': html_body,
                        'subtype_xmlid': 'mail.mt_note',
                    }
                    if supervisor and supervisor.partner_id:
                        post_kwargs['author_id'] = supervisor.partner_id.id
                    rec.sudo().message_post(**post_kwargs)
            except Exception:
                _logger.exception('Error publicando nota en Chatter para preoperacional %s', rec.id)

            if not supervisor:
                continue

            # 2. Alerta instantánea en pantalla (bus.bus -> 0 correos)
            if rec.state == 'no_apto':
                toast_type = 'danger'
                toast_title = _('BLOQUEO Preoperacional: %s') % plate
                toast_msg = _('%s reportó %s falla(s) crítica(s) y %s alerta(s) documental(es).') % (
                    conductor, rec.critical_fail_count, rec.doc_alert_count
                )
            elif has_warning:
                toast_type = 'warning'
                toast_title = _('Alerta Preoperacional: %s') % plate
                toast_msg = _('%s registró %s novedad(es) / %s alerta(s) de documentos.') % (
                    conductor, rec.fail_count, rec.doc_alert_count
                )
            else:
                toast_type = 'success'
                toast_title = _('Preoperacional OK: %s') % plate
                toast_msg = _('%s completó el preoperacional a las %s en estado Apto.') % (conductor, hora)

            try:
                if supervisor.partner_id and hasattr(self.env['bus.bus'], '_sendone'):
                    self.env['bus.bus'].sudo()._sendone(
                        supervisor.partner_id,
                        'simple_notification',
                        {
                            'title': toast_title,
                            'message': toast_msg,
                            'type': toast_type,
                            'sticky': has_warning,
                        },
                    )
            except Exception:
                _logger.exception('Error enviando bus.bus simple_notification para preoperacional %s', rec.id)

            # 3. Actividad en la bandeja de Odoo (sin correo gracias a mail_activity_quick_update=True)
            if (has_warning or CREATE_ACTIVITY_ON_APTO) and todo_type:
                summary_text = (
                    _('URGENTE [%s]: Revisar fallas / documentos del preoperacional') % plate
                    if has_warning
                    else _('Preoperacional completado: %s') % plate
                )
                try:
                    with self.env.cr.savepoint():
                        Activity.with_context(mail_activity_quick_update=True).create({
                            'res_model_id': model_id,
                            'res_id': rec.id,
                            'activity_type_id': todo_type.id,
                            'summary': summary_text,
                            'note': html_body,
                            'user_id': supervisor.id,
                            'date_deadline': rec.inspection_date or fields.Date.context_today(self),
                        })
                except Exception:
                    _logger.exception('Error creando mail.activity para preoperacional %s', rec.id)

    def action_supervisor_resolve(self):
        """Permite al supervisor marcar la novedad como resuelta y rehabilitar el vehículo para operar y generar FUEC."""
        for rec in self:
            rec.write({
                'state': 'resuelto',
                'resolved_by_id': self.env.user.id,
                'resolved_date': fields.Datetime.now(),
            })
            rec.activity_ids.sudo().action_done()
            rec.message_post(
                body=Markup(
                    '<p><b>Novedad resuelta y operación rehabilitada</b> por %s.%s</p>'
                ) % (
                    escape(self.env.user.name),
                    Markup('<br/>Nota: %s') % escape(rec.resolution_notes) if rec.resolution_notes else '',
                ),
                subtype_xmlid='mail.mt_note',
            )

    def action_open_expediente(self):
        """Abre el Expediente Vehicular asociado."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Expediente Vehicular'),
            'res_model': 'gestion.vehiculo',
            'res_id': self.expediente_id.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def action_open_contacto(self):
        """Abre la ficha del conductor en Gestión Contactos."""
        self.ensure_one()
        if not self.contacto_id:
            return False
        return {
            'type': 'ir.actions.act_window',
            'name': _('Conductor'),
            'res_model': 'gestion.contacto',
            'res_id': self.contacto_id.id,
            'view_mode': 'form',
            'target': 'current',
        }

    @api.model
    def _cron_check_missing_daily_preoperacional(self):
        """Revisa vehículos activos sin preoperacional hoy y notifica al supervisor internamente (sin correos)."""
        today_col = datetime.now(COLOMBIA_TZ).date()
        Expediente = self.env['gestion.vehiculo'].sudo()
        active_vehicles = Expediente.search([('state', '=', 'activo')])
        done_today = self.sudo().search([('inspection_date', '=', today_col)])
        done_exp_ids = set(done_today.mapped('expediente_id').ids)

        missing = active_vehicles.filtered(lambda e: e.id not in done_exp_ids)
        if not missing:
            return

        by_supervisor = {}
        fallback_user = self.env.ref('base.user_admin', raise_if_not_found=False)
        for exp in missing:
            sup = exp.supervisor_id or fallback_user
            if sup:
                by_supervisor.setdefault(sup, []).append(exp)

        Activity = self.env['mail.activity'].sudo()
        ActivityType = self.env['mail.activity.type'].sudo()
        exp_model_id = self.env['ir.model']._get_id('gestion.vehiculo')
        todo_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False) or ActivityType.search([], limit=1)

        for supervisor, exp_list in by_supervisor.items():
            plates_str = ', '.join(e.license_plate or e.display_name for e in exp_list)
            try:
                if supervisor.partner_id and hasattr(self.env['bus.bus'], '_sendone'):
                    self.env['bus.bus'].sudo()._sendone(
                        supervisor.partner_id,
                        'simple_notification',
                        {
                            'title': _('Vehículos sin Preoperacional hoy (%s)') % len(exp_list),
                            'message': _('Pendientes: %s') % plates_str,
                            'type': 'warning',
                            'sticky': True,
                        },
                    )
            except Exception:
                _logger.exception('Error enviando notificacion cron preoperacional')

            if todo_type:
                try:
                    with self.env.cr.savepoint():
                        Activity.with_context(mail_activity_quick_update=True).create({
                            'res_model_id': exp_model_id,
                            'res_id': exp_list[0].id,
                            'activity_type_id': todo_type.id,
                            'summary': _('Control Diario: %s vehículo(s) sin preoperacional hoy') % len(exp_list),
                            'note': Markup('<p>Placas pendientes hoy (%s): <b>%s</b></p>') % (
                                today_col.strftime('%d/%m/%Y'),
                                escape(plates_str),
                            ),
                            'user_id': supervisor.id,
                            'date_deadline': today_col,
                        })
                except Exception:
                    _logger.exception('Error creando actividad cron preoperacional')


class GestionPreoperacionalLinea(models.Model):
    """Detalle evaluado de cada ítem del checklist con evidencia fotográfica opcional."""
    _name = 'gestion.preoperacional.linea'
    _description = 'Línea de Verificación Preoperacional'
    _order = 'category asc, sequence asc, id asc'

    preoperacional_id = fields.Many2one(
        comodel_name='gestion.preoperacional',
        string='Preoperacional',
        required=True,
        ondelete='cascade',
    )
    item_id = fields.Many2one(
        comodel_name='gestion.preoperacional.item',
        string='Ítem Evaluado',
        required=True,
        ondelete='restrict',
    )
    category = fields.Selection(related='item_id.category', store=True, readonly=True)
    sequence = fields.Integer(related='item_id.sequence', store=True, readonly=True)
    is_critical = fields.Boolean(related='item_id.is_critical', store=True, readonly=True)
    answer = fields.Selection(
        selection=[
            ('cumple', 'Cumple'),
            ('no_cumple', 'No Cumple'),
            ('na', 'N/A'),
        ],
        string='Resultado',
        required=True,
        default='cumple',
    )
    notes = fields.Char(string='Detalle de Novedad')
    evidence_photo = fields.Binary(string='Foto Evidencia', attachment=True)
    evidence_filename = fields.Char(string='Archivo Foto')
