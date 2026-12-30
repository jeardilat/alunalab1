# -*- coding: utf-8 -*-
import logging
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

from markupsafe import Markup, escape

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# =============================================================================
# PARÁMETROS AJUSTABLES DEL FLUJO ENCADENADO (PREOPERACIONAL 05:00 AM -> PLANILLA)
# =============================================================================
COLOMBIA_TZ = ZoneInfo('America/Bogota')

# Estados del preoperacional que habilitan el envío automático del enlace de la Planilla.
# Por defecto: 'apto', 'con_novedad' y 'resuelto'. Nunca envía si el vehículo quedó 'no_apto'.
# Si prefieres restringirlo estrictamente a aprobados sin novedad, usa ('apto', 'resuelto').
ALLOWED_PREOP_STATES_FOR_PLANILLA = ('apto', 'con_novedad', 'resuelto')

# Activa el respaldo automático por correo electrónico tanto en Preoperacional (05:00 AM) como en Planilla
SEND_EMAIL_BACKUP_ON_PREOP = True
SEND_EMAIL_BACKUP_ON_PLANILLA = True

# Registra trazabilidad interna en el Chatter del Expediente Vehicular
LOG_PLANILLA_DISPATCH_IN_CHATTER = True

# Si True, el cron de respaldo omite el envío si el vehículo ya registró una planilla hoy
SKIP_IF_PLANILLA_EXISTS_TODAY = True

# Plantilla del mensaje de Planilla (variables: {conductor}, {placa}, {proyecto}, {enlace})
PLANILLA_MESSAGE_TEMPLATE = (
    'Hola {conductor}, gracias por completar el preoperacional del vehículo *{placa}* ({proyecto}). '
    'Ya puedes diligenciar tu Planilla Diaria en este enlace:\n{enlace}'
)


def _extract_partner_phone(partner):
    """Obtiene el celular o teléfono disponible de un contacto res.partner."""
    if not partner:
        return ''
    return (getattr(partner, 'mobile', False) or getattr(partner, 'phone', False) or '').strip()


def _format_colombia_phone(raw_phone, wa_cfg=False):
    """Formatea un teléfono colombiano reutilizando la lógica de wa_cfg si existe."""
    if wa_cfg and hasattr(wa_cfg, '_format_phone'):
        return wa_cfg._format_phone(raw_phone)
    digits = ''.join(ch for ch in (raw_phone or '') if ch.isdigit())
    if not digits:
        return ''
    if len(digits) == 10 and not digits.startswith('57'):
        return f'57{digits}'
    return digits


def _send_direct_email(env, email_to, subject, body_html, record_ref=False):
    """
    Envía un correo electrónico automático mediante mail.mail dentro de un savepoint
    para no interrumpir nunca el flujo operativo si el servidor SMTP presenta fallos.
    Devuelve tupla (estado, detalle): 'sent' | 'no_email' | 'failed'.
    """
    clean_email = (email_to or '').strip()
    if not clean_email:
        return 'no_email', _('El conductor no tiene correo electrónico registrado.')

    try:
        with env.cr.savepoint():
            mail_vals = {
                'subject': subject,
                'email_to': clean_email,
                'body_html': body_html,
                'auto_delete': False,
            }
            if record_ref:
                mail_vals['model'] = record_ref._name
                mail_vals['res_id'] = record_ref.id
            mail = env['mail.mail'].sudo().create(mail_vals)
            mail.send()
            return 'sent', _('Correo enviado a %s.') % clean_email
    except Exception as exc:
        _logger.exception('Error enviando correo automático a %s', clean_email)
        return 'failed', str(exc)[:300]


class GestionPreoperacionalWaLogEmailInherit(models.Model):
    """
    Extiende la bitácora del envío diario de Preoperacional (05:00 AM) para agregar
    respaldo automático por Correo Electrónico + registro en Chatter (Opción B)
    sin modificar el motor principal de whatsapp_cron.py.
    """
    _inherit = 'gestion.preoperacional.wa.log'

    email_to = fields.Char(string='Correo Destinatario', readonly=True)
    email_state = fields.Selection(
        selection=[
            ('sent', 'Correo Enviado'),
            ('no_email', 'Sin Correo'),
            ('failed', 'Error Correo'),
        ],
        string='Estado Correo',
        readonly=True,
    )

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        if not SEND_EMAIL_BACKUP_ON_PREOP:
            return records

        for rec in records:
            if not rec.driver_id or not rec.qr_url:
                continue
            driver_name = rec.driver_id.name or _('Conductor')
            plate = rec.license_plate or (rec.expediente_id.license_plate if rec.expediente_id else '')
            project_name = rec.contrato_id.name if rec.contrato_id else _('Operación General')
            subject = _('Alistamiento Preoperacional Diario · Vehículo %s') % plate
            body_html = Markup(
                '<div style="font-family: Arial, sans-serif; font-size: 14px; color: #1e293b;">'
                '<p>Hola <strong>%(driver)s</strong>, buenos días.</p>'
                '<p>Por favor diligencia el <strong>Alistamiento Preoperacional Diario</strong> '
                'del vehículo <strong>%(plate)s</strong> (%(project)s) antes de iniciar ruta:</p>'
                '<p style="margin: 18px 0;">'
                '<a href="%(url)s" style="background-color: #0f766e; color: #ffffff; padding: 10px 18px; '
                'text-decoration: none; border-radius: 6px; font-weight: bold;">Abrir Formulario Preoperacional</a>'
                '</p>'
                '<p style="font-size: 12px; color: #64748b;">Enlace directo: <a href="%(url)s">%(url)s</a></p>'
                '</div>'
            ) % {
                'driver': escape(driver_name),
                'plate': escape(plate),
                'project': escape(project_name),
                'url': escape(rec.qr_url),
            }
            email_state, email_detail = _send_direct_email(
                self.env,
                rec.driver_id.email,
                subject,
                body_html,
                record_ref=rec.expediente_id,
            )
            update_vals = {
                'email_to': (rec.driver_id.email or '').strip() or False,
                'email_state': email_state,
            }
            if email_detail:
                prev_resp = (rec.api_response or '').strip()
                update_vals['api_response'] = f'{prev_resp}\n[Correo] {email_detail}'.strip()
            rec.sudo().write(update_vals)
        return records


class GestionPlanillaDispatchLog(models.Model):
    """
    Bitácora y motor de envío encadenado de la Planilla Diaria (Opción B + C):
    1) Disparo inmediato apenas el conductor completa su Preoperacional habilitado del día.
    2) Cron de respaldo cada 15 minutos para garantizar que ningún vehículo habilitado quede sin enlace.
    Despacha por WhatsApp API (reutilizando gestion.preoperacional.wa.config) + Correo + Chatter,
    evitando envíos duplicados en el mismo día.
    """
    _name = 'gestion.planilla.dispatch.log'
    _description = 'Bitácora de Envíos Automáticos de Planilla Diaria'
    _order = 'create_date desc, id desc'

    dispatch_date = fields.Date(
        string='Fecha Envío',
        required=True,
        default=lambda self: datetime.now(COLOMBIA_TZ).date(),
        index=True,
    )
    expediente_id = fields.Many2one(
        comodel_name='gestion.vehiculo',
        string='Vehículo',
        required=True,
        ondelete='cascade',
        index=True,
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
    preoperacional_id = fields.Many2one(
        comodel_name='gestion.preoperacional',
        string='Preoperacional Habilitante',
        ondelete='set null',
    )
    driver_id = fields.Many2one(
        comodel_name='res.partner',
        string='Conductor',
    )
    driver_role = fields.Selection(
        selection=[
            ('driver_1', 'Conductor 1'),
            ('driver_2', 'Conductor 2'),
        ],
        string='Rol',
        default='driver_1',
        required=True,
    )
    trigger_source = fields.Selection(
        selection=[
            ('inmediato', 'Inmediato (al llenar Preoperacional)'),
            ('cron_respaldo', 'Cron de Respaldo (15 min)'),
            ('manual', 'Envío Manual'),
        ],
        string='Origen del Disparo',
        default='inmediato',
        required=True,
    )
    phone_formatted = fields.Char(string='Teléfono WhatsApp')
    email_to = fields.Char(string='Correo Destinatario')
    portal_url = fields.Char(string='Enlace Planilla')
    message_body = fields.Text(string='Mensaje')
    wa_state = fields.Selection(
        selection=[
            ('sent', 'WhatsApp Enviado'),
            ('pending_manual', 'Cola Manual WA'),
            ('failed', 'Error / Sin Dato WA'),
        ],
        string='Estado WhatsApp',
        default='pending_manual',
        required=True,
    )
    email_state = fields.Selection(
        selection=[
            ('sent', 'Correo Enviado'),
            ('no_email', 'Sin Correo'),
            ('failed', 'Error Correo'),
            ('skipped', 'Omitido'),
        ],
        string='Estado Correo',
        default='skipped',
        required=True,
    )
    api_response = fields.Text(string='Detalle de Respuesta')

    def action_open_wa_web(self):
        """Abre WhatsApp Web con el mensaje de la Planilla listo para reenviar manualmente en 1 clic."""
        self.ensure_one()
        encoded = quote(self.message_body or '')
        phone = ''.join(ch for ch in (self.phone_formatted or '') if ch.isdigit())
        url = f'https://wa.me/{phone}?text={encoded}' if phone else f'https://wa.me/?text={encoded}'
        return {
            'type': 'ir.actions.act_url',
            'url': url,
            'target': 'new',
        }

    def action_retry_send(self):
        """Reintenta el envío de WhatsApp API y Correo para un registro de bitácora."""
        wa_cfg = self.env['gestion.preoperacional.wa.config'].sudo().search([('active', '=', True)], limit=1)
        for rec in self:
            plate = rec.license_plate or ''
            driver_name = rec.driver_id.name if rec.driver_id else _('Conductor')
            url = rec.portal_url or (rec.expediente_id.planilla_portal_url if rec.expediente_id else '')

            if wa_cfg:
                wa_state, wa_detail = wa_cfg._send_via_provider(
                    rec.phone_formatted or '',
                    rec.message_body or '',
                    driver_name,
                    plate,
                    url,
                )
            else:
                wa_state, wa_detail = 'pending_manual', _('Sin configuración WhatsApp API activa.')

            email_state, email_detail = 'skipped', ''
            if SEND_EMAIL_BACKUP_ON_PLANILLA:
                subject = _('Planilla Diaria Habilitada · Vehículo %s') % plate
                body_html = rec._build_planilla_email_html(
                    driver_name, plate, rec.contrato_id.name if rec.contrato_id else '', url
                )
                email_state, email_detail = _send_direct_email(
                    self.env,
                    rec.email_to or (rec.driver_id.email if rec.driver_id else ''),
                    subject,
                    body_html,
                    record_ref=rec.expediente_id,
                )

            rec.sudo().write({
                'wa_state': wa_state,
                'email_state': email_state,
                'api_response': f'[WhatsApp] {wa_detail}\n[Correo] {email_detail}'.strip(),
            })
        return True

    @api.model
    def _build_planilla_email_html(self, driver_name, plate, project_name, url):
        """Construye el cuerpo HTML limpio del correo de Planilla Diaria."""
        return Markup(
            '<div style="font-family: Arial, sans-serif; font-size: 14px; color: #1e293b;">'
            '<p>Hola <strong>%(driver)s</strong>,</p>'
            '<p>Tu preoperacional diario del vehículo <strong>%(plate)s</strong> (%(project)s) '
            'quedó registrado correctamente. Ya puedes diligenciar tu <strong>Planilla Diaria</strong> aquí:</p>'
            '<p style="margin: 18px 0;">'
            '<a href="%(url)s" style="background-color: #2563eb; color: #ffffff; padding: 10px 18px; '
            'text-decoration: none; border-radius: 6px; font-weight: bold;">Abrir Planilla Diaria</a>'
            '</p>'
            '<p style="font-size: 12px; color: #64748b;">Enlace directo: <a href="%(url)s">%(url)s</a></p>'
            '</div>'
        ) % {
            'driver': escape(driver_name or _('Conductor')),
            'plate': escape(plate or ''),
            'project': escape(project_name or _('Operación General')),
            'url': escape(url or ''),
        }

    @api.model
    def _already_dispatched_today(self, expediente, dispatch_date, driver_role):
        """Verifica si ya se despachó el enlace de la planilla hoy para ese vehículo y rol."""
        return bool(self.sudo().search([
            ('expediente_id', '=', expediente.id),
            ('dispatch_date', '=', dispatch_date),
            ('driver_role', '=', driver_role),
            ('wa_state', 'in', ('sent', 'pending_manual')),
        ], limit=1) or self.sudo().search([
            ('expediente_id', '=', expediente.id),
            ('dispatch_date', '=', dispatch_date),
            ('driver_role', '=', driver_role),
            ('email_state', '=', 'sent'),
        ], limit=1))

    @api.model
    def _has_planilla_today(self, expediente, today_col):
        """Comprueba si el vehículo ya registró una planilla en la fecha actual."""
        if not SKIP_IF_PLANILLA_EXISTS_TODAY or 'gestion.planilla' not in self.env:
            return False
        Planilla = self.env['gestion.planilla'].sudo()
        if 'expediente_id' not in Planilla._fields or 'date' not in Planilla._fields:
            return False
        domain = [('expediente_id', '=', expediente.id), ('date', '=', today_col)]
        if 'state' in Planilla._fields:
            domain.append(('state', '!=', 'anulada'))
        return bool(Planilla.search(domain, limit=1))

    @api.model
    def dispatch_planilla_for_expediente(self, expediente, preoperacional=False, trigger_source='inmediato', force=False):
        """
        Despacha el enlace de la Planilla Diaria para un expediente vehicular por WhatsApp API + Correo + Chatter.
        Reutiliza la configuración activa de gestion.preoperacional.wa.config.
        """
        if not expediente or not expediente.exists():
            return self.browse()
        if not force and getattr(expediente, 'state', 'activo') != 'activo':
            return self.browse()

        today_col = datetime.now(COLOMBIA_TZ).date()
        if not force and trigger_source == 'cron_respaldo' and self._has_planilla_today(expediente, today_col):
            return self.browse()

        url = expediente.planilla_portal_url or ''
        if not url:
            return self.browse()
        if url.startswith('/'):
            base_url = self.env['ir.config_parameter'].sudo().get_param('web.base.url', '').rstrip('/')
            if base_url:
                url = f'{base_url}{url}'

        wa_cfg = self.env['gestion.preoperacional.wa.config'].sudo().search([('active', '=', True)], limit=1)
        include_driver_2 = bool(wa_cfg and wa_cfg.send_to_driver_2)

        recipients = []
        if expediente.driver_1_id:
            recipients.append(('driver_1', expediente.driver_1_id))
        if include_driver_2 and getattr(expediente, 'driver_2_id', False):
            recipients.append(('driver_2', expediente.driver_2_id))
        if not recipients:
            return self.browse()

        plate = expediente.license_plate or expediente.display_name or ''
        project_name = expediente.contrato_id.name if getattr(expediente, 'contrato_id', False) else _('Operación General')
        created_logs = self.sudo().browse()

        for role, driver in recipients:
            if not force and self._already_dispatched_today(expediente, today_col, role):
                continue

            driver_name = driver.name or _('Conductor')
            phone_fmt = _format_colombia_phone(_extract_partner_phone(driver), wa_cfg=wa_cfg)
            msg_text = PLANILLA_MESSAGE_TEMPLATE.format(
                conductor=driver_name,
                placa=plate,
                proyecto=project_name,
                enlace=url,
            )

            # 1. Envío vía WhatsApp API (reutilizando proveedor configurado en gestión operativa)
            if wa_cfg:
                wa_state, wa_detail = wa_cfg._send_via_provider(phone_fmt, msg_text, driver_name, plate, url)
            else:
                wa_state, wa_detail = 'pending_manual', _('Sin configuración activa en gestion.preoperacional.wa.config.')

            # 2. Respaldo automático por Correo Electrónico
            email_to = (driver.email or '').strip()
            if SEND_EMAIL_BACKUP_ON_PLANILLA:
                subject = _('Planilla Diaria Habilitada · Vehículo %s') % plate
                body_html = self._build_planilla_email_html(driver_name, plate, project_name, url)
                email_state, email_detail = _send_direct_email(
                    self.env, email_to, subject, body_html, record_ref=expediente
                )
            else:
                email_state, email_detail = 'skipped', _('Respaldo por correo desactivado.')

            log_rec = self.sudo().create({
                'dispatch_date': today_col,
                'expediente_id': expediente.id,
                'preoperacional_id': preoperacional.id if preoperacional else False,
                'driver_id': driver.id,
                'driver_role': role,
                'trigger_source': trigger_source,
                'phone_formatted': phone_fmt,
                'email_to': email_to or False,
                'portal_url': url,
                'message_body': msg_text,
                'wa_state': wa_state,
                'email_state': email_state,
                'api_response': f'[WhatsApp] {wa_detail}\n[Correo] {email_detail}'.strip(),
            })
            created_logs |= log_rec

            # 3. Trazabilidad en el Chatter del Expediente Vehicular
            if LOG_PLANILLA_DISPATCH_IN_CHATTER:
                try:
                    with self.env.cr.savepoint():
                        trigger_label = dict(self._fields['trigger_source'].selection).get(trigger_source, trigger_source)
                        wa_label = dict(self._fields['wa_state'].selection).get(wa_state, wa_state)
                        mail_label = dict(self._fields['email_state'].selection).get(email_state, email_state)
                        expediente.sudo().message_post(
                            body=Markup(
                                '<p><strong>📋 Envío automático de Planilla Diaria (%(trigger)s)</strong><br/>'
                                'Conductor: <b>%(driver)s</b><br/>'
                                'WhatsApp: <b>%(wa)s</b> | Correo: <b>%(mail)s</b><br/>'
                                'Enlace: <a href="%(url)s">%(url)s</a></p>'
                            ) % {
                                'trigger': escape(trigger_label),
                                'driver': escape(driver_name),
                                'wa': escape(wa_label),
                                'mail': escape(mail_label),
                                'url': escape(url),
                            },
                            subtype_xmlid='mail.mt_note',
                        )
                except Exception:
                    _logger.exception('No se pudo publicar nota de envío de planilla en Chatter del vehículo %s', expediente.id)

        return created_logs

    @api.model
    def _cron_dispatch_pending_planillas(self):
        """
        Cron de respaldo (cada 15 minutos): busca vehículos activos que ya diligenciaron
        su preoperacional habilitado hoy y aún no han recibido el enlace de la Planilla Diaria.
        """
        today_col = datetime.now(COLOMBIA_TZ).date()
        wa_cfg = self.env['gestion.preoperacional.wa.config'].sudo().search([('active', '=', True)], limit=1)
        if wa_cfg and hasattr(wa_cfg, '_is_operating_day') and not wa_cfg._is_operating_day(today_col):
            return

        if 'gestion.preoperacional' not in self.env:
            return

        Preop = self.env['gestion.preoperacional'].sudo()
        date_field = 'inspection_date' if 'inspection_date' in Preop._fields else 'create_date'
        domain = [('state', 'in', list(ALLOWED_PREOP_STATES_FOR_PLANILLA))]
        if date_field == 'inspection_date':
            domain.append(('inspection_date', '=', today_col))
        else:
            start_dt = datetime.combine(today_col, datetime.min.time())
            domain.append(('create_date', '>=', start_dt))

        preops_today = Preop.search(domain, order='id desc')
        processed_exp_ids = set()
        for preop in preops_today:
            exp = preop.expediente_id
            if not exp or exp.id in processed_exp_ids:
                continue
            if getattr(exp, 'state', 'activo') != 'activo':
                continue
            processed_exp_ids.add(exp.id)
            try:
                self.dispatch_planilla_for_expediente(
                    exp,
                    preoperacional=preop,
                    trigger_source='cron_respaldo',
                    force=False,
                )
            except Exception:
                _logger.exception('Error en cron de respaldo de planilla para vehículo %s', exp.id)


class GestionPreoperacionalPlanillaTrigger(models.Model):
    """
    Engancha el cierre exitoso del Preoperacional (y la resolución del supervisor) para
    disparar de inmediato el envío de la Planilla Diaria al conductor (Opción C).
    """
    _inherit = 'gestion.preoperacional'

    def _trigger_planilla_dispatch_if_allowed(self):
        Dispatch = self.env['gestion.planilla.dispatch.log'].sudo()
        for rec in self:
            if rec.state not in ALLOWED_PREOP_STATES_FOR_PLANILLA or not rec.expediente_id:
                continue
            try:
                with self.env.cr.savepoint():
                    Dispatch.dispatch_planilla_for_expediente(
                        rec.expediente_id,
                        preoperacional=rec,
                        trigger_source='inmediato',
                        force=False,
                    )
            except Exception:
                _logger.exception(
                    'Error en disparo inmediato de planilla tras preoperacional %s', rec.id
                )

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._trigger_planilla_dispatch_if_allowed()
        return records

    def action_supervisor_resolve(self):
        res = super().action_supervisor_resolve()
        self._trigger_planilla_dispatch_if_allowed()
        return res


class GestionVehiculoPlanillaDispatchInherit(models.Model):
    """Agrega acceso a la bitácora y envío inmediato (WA API + Correo) desde el Expediente Vehicular."""
    _inherit = 'gestion.vehiculo'

    planilla_dispatch_log_ids = fields.One2many(
        comodel_name='gestion.planilla.dispatch.log',
        inverse_name='expediente_id',
        string='Bitácora Envíos Planilla',
        readonly=True,
    )
    planilla_dispatch_count = fields.Integer(
        string='Envíos Planilla',
        compute='_compute_planilla_dispatch_count',
    )

    @api.depends('planilla_dispatch_log_ids')
    def _compute_planilla_dispatch_count(self):
        for rec in self:
            rec.planilla_dispatch_count = len(rec.planilla_dispatch_log_ids)

    def action_send_planilla_now(self):
        """Dispara manualmente el envío de la Planilla por WhatsApp API + Correo + Chatter."""
        self.ensure_one()
        if not self.driver_1_id:
            raise UserError(_('Este vehículo no tiene Conductor 1 asignado para enviar la Planilla.'))
        logs = self.env['gestion.planilla.dispatch.log'].dispatch_planilla_for_expediente(
            self,
            trigger_source='manual',
            force=True,
        )
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Envío de Planilla procesado'),
                'message': _('Se registraron %d envío(s) en la bitácora (WhatsApp + Correo + Chatter).') % len(logs),
                'type': 'success',
                'sticky': False,
            },
        }

    def action_open_planilla_dispatch_logs(self):
        """Abre la bitácora de envíos automáticos de Planilla de este vehículo."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Bitácora Envíos Planilla · %s') % (self.license_plate or self.display_name),
            'res_model': 'gestion.planilla.dispatch.log',
            'view_mode': 'list,form',
            'domain': [('expediente_id', '=', self.id)],
            'context': {'default_expediente_id': self.id},
        }
