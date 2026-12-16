# -*- coding: utf-8 -*-
import json
import logging
from datetime import datetime
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from markupsafe import Markup, escape

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# Parámetros ajustables por defecto
COLOMBIA_TZ = ZoneInfo('America/Bogota')
DEFAULT_COUNTRY_CODE = '57'         # Indicativo telefónico Colombia (+57)
HTTP_TIMEOUT_SECONDS = 15           # Tiempo máximo de espera por petición hacia la API de WhatsApp
LOG_IN_VEHICLE_CHATTER = True       # Deja nota interna (sin correos) en el Chatter de cada vehículo procesado


class GestionPreoperacionalWaConfig(models.Model):
    """Configuración del envío automático diario por WhatsApp para conductores activos."""
    _name = 'gestion.preoperacional.wa.config'
    _description = 'Configuración Envío Diario WhatsApp Preoperacional'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(
        string='Nombre de Configuración',
        required=True,
        default='Envío Diario Preoperacional',
        tracking=True,
    )
    active = fields.Boolean(
        string='Envío Automático Activo',
        default=True,
        tracking=True,
        help='Si está desmarcado, el cron diario no enviará mensajes automáticos.',
    )
    provider_type = fields.Selection(
        selection=[
            ('evolution_api', 'API REST / Evolution API (Texto directo)'),
            ('meta_cloud', 'WhatsApp Cloud API Oficial (Meta — Plantilla)'),
            ('odoo_whatsapp', 'Módulo Nativo WhatsApp de Odoo Enterprise'),
            ('manual_queue', 'Solo Generar Cola Diaria (Sin API / Envío Manual)'),
        ],
        string='Proveedor de WhatsApp',
        required=True,
        default='manual_queue',
        tracking=True,
    )

    # Credenciales API REST / Evolution API / Meta
    api_url = fields.Char(
        string='URL Endpoint API',
        help='Ej. Evolution API: https://tu-servidor/message/sendText/mi-instancia | Meta: https://graph.facebook.com/v20.0/PHONE_ID/messages',
    )
    api_token = fields.Char(
        string='Token / API Key',
        help='Clave apikey (Evolution API) o Bearer Token (Meta Cloud API).',
    )
    meta_template_name = fields.Char(
        string='Nombre Plantilla Meta / Odoo',
        default='recordatorio_preoperacional',
        help='Nombre exacto de la plantilla aprobada en WhatsApp Business (requerido para Meta Cloud API y Odoo WhatsApp).',
    )
    meta_language_code = fields.Char(
        string='Código Idioma Plantilla',
        default='es',
    )

    # Reglas operativas de envío
    operating_days = fields.Selection(
        selection=[
            ('all', 'Todos los días (Lunes a Domingo)'),
            ('mon_sat', 'Lunes a Sábado'),
            ('mon_fri', 'Lunes a Viernes'),
        ],
        string='Días de Envío',
        required=True,
        default='all',
        tracking=True,
    )
    send_to_driver_2 = fields.Boolean(
        string='Incluir Conductor 2',
        default=False,
        tracking=True,
        help='Si está activo, también envía el enlace al Conductor 2 cuando el vehículo tenga uno asignado.',
    )
    skip_if_done_today = fields.Boolean(
        string='Omitir si ya llenó hoy',
        default=True,
        tracking=True,
        help='No envía recordatorio si el vehículo ya tiene un preoperacional registrado en la fecha actual.',
    )
    message_template = fields.Text(
        string='Plantilla de Mensaje',
        required=True,
        default=(
            'Hola {conductor}, buenos días. Por favor diligencia el preoperacional diario '
            'del vehículo *{placa}* ({proyecto}) antes de iniciar ruta en este enlace:\n{enlace}'
        ),
        help='Variables disponibles: {conductor}, {placa}, {proyecto}, {enlace}',
    )
    log_ids = fields.One2many(
        comodel_name='gestion.preoperacional.wa.log',
        inverse_name='config_id',
        string='Últimos Envíos Generados',
    )
    log_count = fields.Integer(
        string='Total Registros en Bitácora',
        compute='_compute_log_count',
    )
    company_id = fields.Many2one(
        comodel_name='res.company',
        string='Empresa',
        required=True,
        default=lambda self: self.env.company,
    )

    @api.depends('log_ids')
    def _compute_log_count(self):
        for rec in self:
            rec.log_count = len(rec.log_ids)

    def _format_phone(self, raw_phone):
        """Normaliza el número de celular dejando solo dígitos y anteponiendo el indicativo de país."""
        digits = ''.join(ch for ch in (raw_phone or '') if ch.isdigit())
        if not digits:
            return ''
        if len(digits) == 10 and not digits.startswith(DEFAULT_COUNTRY_CODE):
            digits = f'{DEFAULT_COUNTRY_CODE}{digits}'
        return digits

    def _is_operating_day(self, date_col):
        """Verifica si la fecha actual en Colombia corresponde a un día habilitado para envío."""
        weekday = date_col.weekday()  # 0=Lunes ... 6=Domingo
        if self.operating_days == 'mon_fri':
            return weekday <= 4
        if self.operating_days == 'mon_sat':
            return weekday <= 5
        return True

    def _render_message(self, driver_name, plate, project_name, url):
        """Reemplaza las variables dinámicas en la plantilla de mensaje."""
        template = self.message_template or ''
        return (
            template
            .replace('{conductor}', driver_name or _('Conductor'))
            .replace('{placa}', plate or '')
            .replace('{proyecto}', project_name or _('Sin contrato'))
            .replace('{enlace}', url or '')
        )

    def _send_via_provider(self, phone, message_text, driver_name, plate, url):
        """
        Despacha un mensaje individual según el proveedor configurado.
        Devuelve tupla (estado_log, detalle_respuesta).
        """
        if not phone:
            return 'failed', _('El conductor no tiene número de celular/teléfono registrado.')

        if self.provider_type == 'manual_queue':
            return 'pending_manual', _('Cola generada sin API externa. Usa el botón WhatsApp Web.')

        if self.provider_type == 'odoo_whatsapp':
            if 'whatsapp.composer' not in self.env:
                return 'failed', _('El módulo nativo "whatsapp" de Odoo Enterprise no está instalado en esta base de datos.')
            try:
                tpl = self.env['whatsapp.template'].sudo().search(
                    [('name', '=', self.meta_template_name or '')],
                    limit=1,
                )
                if not tpl:
                    return 'failed', _('No se encontró la plantilla "%s" en Odoo WhatsApp.') % (self.meta_template_name or '')
                composer = self.env['whatsapp.composer'].sudo().create({
                    'wa_template_id': tpl.id,
                    'phone': f'+{phone}',
                })
                composer._send_whatsapp_template(force_send_by_cron=True)
                return 'sent', _('Enviado mediante módulo nativo Odoo WhatsApp.')
            except Exception as exc:
                _logger.exception('Error enviando vía Odoo WhatsApp a %s', phone)
                return 'failed', str(exc)

        if not self.api_url or not self.api_token:
            return 'failed', _('Falta configurar URL Endpoint API o Token / API Key en la configuración.')

        try:
            if self.provider_type == 'evolution_api':
                payload = json.dumps({
                    'number': phone,
                    'text': message_text,
                }).encode('utf-8')
                headers = {
                    'Content-Type': 'application/json',
                    'apikey': self.api_token,
                }
            else:
                payload = json.dumps({
                    'messaging_product': 'whatsapp',
                    'to': phone,
                    'type': 'template',
                    'template': {
                        'name': self.meta_template_name or 'recordatorio_preoperacional',
                        'language': {'code': self.meta_language_code or 'es'},
                        'components': [{
                            'type': 'body',
                            'parameters': [
                                {'type': 'text', 'text': driver_name or 'Conductor'},
                                {'type': 'text', 'text': plate or ''},
                                {'type': 'text', 'text': url or ''},
                            ],
                        }],
                    },
                }).encode('utf-8')
                headers = {
                    'Content-Type': 'application/json',
                    'Authorization': f'Bearer {self.api_token}',
                }

            req = Request(self.api_url.strip(), data=payload, headers=headers, method='POST')
            with urlopen(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:
                resp_body = resp.read().decode('utf-8', errors='replace')[:400]
                return 'sent', f'HTTP {resp.status}: {resp_body}'
        except HTTPError as http_err:
            err_detail = http_err.read().decode('utf-8', errors='replace')[:400]
            _logger.warning('HTTPError enviando WhatsApp a %s: %s', phone, err_detail)
            return 'failed', f'HTTP {http_err.code}: {err_detail}'
        except URLError as url_err:
            _logger.warning('URLError enviando WhatsApp a %s: %s', phone, url_err.reason)
            return 'failed', f'Error de conexión: {url_err.reason}'
        except Exception as exc:
            _logger.exception('Error inesperado enviando WhatsApp a %s', phone)
            return 'failed', str(exc)

    def action_run_daily_whatsapp_now(self):
        """Ejecuta el envío respetando las reglas del día y registra el resumen en el Chatter."""
        self.ensure_one()
        stats = self._execute_dispatch_batch(trigger_label=_('Ejecución Manual'), force_test=False)
        return self._build_feedback_notification(stats)

    def action_force_test_whatsapp_now(self):
        """Ejecuta una prueba inmediata ignorando si el vehículo ya llenó preoperacional o ya recibió envío hoy."""
        self.ensure_one()
        stats = self._execute_dispatch_batch(trigger_label=_('Prueba Forzada Manual'), force_test=True)
        return self._build_feedback_notification(stats)

    def _build_feedback_notification(self, stats):
        """Muestra en pantalla el desglose exacto de vehículos evaluados, omitidos y procesados."""
        msg = _(
            'Vehículos activos evaluados: %(active)s | Procesados ahora: %(proc)s '
            '(Enviados: %(sent)s, Cola manual: %(pend)s, Errores: %(err)s) | '
            'Omitidos por ya tener preoperacional hoy: %(skip_done)s | '
            'Omitidos por envío previo hoy: %(skip_prev)s.'
        ) % {
            'active': stats['total_active'],
            'proc': stats['processed'],
            'sent': stats['sent'],
            'pend': stats['pending_manual'],
            'err': stats['failed'],
            'skip_done': stats['skipped_done'],
            'skip_prev': stats['skipped_already_logged'],
        }
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Resultado Ejecución WhatsApp'),
                'message': msg,
                'type': 'success' if stats['processed'] > 0 else 'warning',
                'sticky': True,
            },
        }

    def action_open_wa_logs(self):
        """Abre la bitácora completa de envíos asociada a esta configuración."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Historial de Envíos WhatsApp'),
            'res_model': 'gestion.preoperacional.wa.log',
            'view_mode': 'list,form',
            'domain': [('config_id', '=', self.id)],
            'target': 'current',
        }

    def _post_chatter_audit(self, stats, trigger_label):
        """Publica una nota interna (sin correos) en el Chatter de la configuración con el resultado del lote."""
        now_col = datetime.now(COLOMBIA_TZ).strftime('%d/%m/%Y %H:%M')
        provider_label = dict(self._fields['provider_type'].selection).get(self.provider_type, self.provider_type)
        body = Markup(
            '<p><strong>%(trigger)s — %(dt)s (Colombia)</strong><br/>'
            'Proveedor: <b>%(prov)s</b><br/>'
            '• Vehículos activos evaluados: <b>%(active)s</b><br/>'
            '• Registros generados/procesados: <b>%(proc)s</b> '
            '(Enviados: <b>%(sent)s</b> · Cola manual: <b>%(pend)s</b> · Errores/Sin dato: <b>%(err)s</b>)<br/>'
            '• Omitidos por ya tener preoperacional hoy: <b>%(skip_done)s</b><br/>'
            '• Omitidos por envío previo hoy: <b>%(skip_prev)s</b></p>'
        ) % {
            'trigger': escape(trigger_label),
            'dt': escape(now_col),
            'prov': escape(provider_label),
            'active': stats['total_active'],
            'proc': stats['processed'],
            'sent': stats['sent'],
            'pend': stats['pending_manual'],
            'err': stats['failed'],
            'skip_done': stats['skipped_done'],
            'skip_prev': stats['skipped_already_logged'],
        }
        self.sudo().message_post(body=body, subtype_xmlid='mail.mt_note')

    def _execute_dispatch_batch(self, trigger_label='Cron Automático', force_test=False):
        """Recorre los vehículos activos, genera/envía los enlaces WhatsApp y deja trazabilidad en Chatter."""
        self.ensure_one()
        today_col = datetime.now(COLOMBIA_TZ).date()
        stats = {
            'total_active': 0,
            'processed': 0,
            'sent': 0,
            'pending_manual': 0,
            'failed': 0,
            'skipped_done': 0,
            'skipped_already_logged': 0,
        }

        if not force_test and not self._is_operating_day(today_col):
            _logger.info('Cron WhatsApp Preoperacional omitido: %s no es día operativo.', today_col)
            self._post_chatter_audit(stats, f'{trigger_label} (Omitido: día no operativo)')
            return stats

        Expediente = self.env['gestion.vehiculo'].sudo()
        Preop = self.env['gestion.preoperacional'].sudo()
        WaLog = self.env['gestion.preoperacional.wa.log'].sudo()

        active_vehicles = Expediente.search([('state', '=', 'activo')], order='license_plate asc')
        stats['total_active'] = len(active_vehicles)

        done_exp_ids = set()
        if self.skip_if_done_today and not force_test:
            done_today = Preop.search([('inspection_date', '=', today_col)])
            done_exp_ids = set(done_today.mapped('expediente_id').ids)

        logged_pairs = set()
        if not force_test:
            already_logged = WaLog.search([
                ('dispatch_date', '=', today_col),
                ('state', 'in', ('sent', 'pending_manual')),
            ])
            logged_pairs = {(log.expediente_id.id, log.driver_id.id) for log in already_logged}

        for exp in active_vehicles:
            if exp.id in done_exp_ids:
                stats['skipped_done'] += 1
                continue

            plate = exp.license_plate or exp.display_name
            project_name = exp.contrato_id.name if exp.contrato_id else _('Sin contrato')
            url = exp.preoperacional_qr_url or ''

            drivers = []
            if exp.driver_1_id:
                drivers.append(('driver_1', exp.driver_1_id))
            if self.send_to_driver_2 and exp.driver_2_id and exp.driver_2_id != exp.driver_1_id:
                drivers.append(('driver_2', exp.driver_2_id))

            if not drivers:
                WaLog.create({
                    'config_id': self.id,
                    'dispatch_date': today_col,
                    'expediente_id': exp.id,
                    'driver_role': 'driver_1',
                    'message_body': self._render_message('', plate, project_name, url),
                    'state': 'failed',
                    'api_response': _('El vehículo activo no tiene Conductor 1 asignado.'),
                })
                stats['processed'] += 1
                stats['failed'] += 1
                continue

            for role_key, partner in drivers:
                if (exp.id, partner.id) in logged_pairs:
                    stats['skipped_already_logged'] += 1
                    continue

                raw_phone = getattr(partner, 'mobile', False) or getattr(partner, 'phone', False) or ''
                clean_phone = self._format_phone(raw_phone)
                msg_text = self._render_message(partner.name, plate, project_name, url)
                status, response_detail = self._send_via_provider(
                    phone=clean_phone,
                    message_text=msg_text,
                    driver_name=partner.name,
                    plate=plate,
                    url=url,
                )
                WaLog.create({
                    'config_id': self.id,
                    'dispatch_date': today_col,
                    'expediente_id': exp.id,
                    'driver_id': partner.id,
                    'driver_role': role_key,
                    'phone_formatted': clean_phone,
                    'qr_url': url,
                    'message_body': msg_text,
                    'state': status,
                    'api_response': response_detail,
                })
                stats['processed'] += 1
                stats[status] += 1

                if LOG_IN_VEHICLE_CHATTER:
                    status_label = dict(WaLog._fields['state'].selection).get(status, status)
                    exp.sudo().message_post(
                        body=Markup(
                            '<p><b>WhatsApp Preoperacional (%(status)s):</b> Enlace generado para '
                            '<b>%(driver)s</b> (%(phone)s).</p>'
                        ) % {
                            'status': escape(status_label),
                            'driver': escape(partner.name),
                            'phone': escape(clean_phone or _('Sin teléfono')),
                        },
                        subtype_xmlid='mail.mt_note',
                    )

        self._post_chatter_audit(stats, trigger_label)
        return stats

    @api.model
    def _cron_send_daily_preoperacional_links(self):
        """Método invocado diariamente por ir.cron para enviar los enlaces de preoperacional por WhatsApp."""
        configs = self.sudo().search([('active', '=', True)])
        if not configs:
            _logger.info('No hay configuración activa en gestion.preoperacional.wa.config para el cron diario.')
            return
        for cfg in configs:
            cfg._execute_dispatch_batch(trigger_label=_('Cron Diario Automático'), force_test=False)


class GestionPreoperacionalWaLog(models.Model):
    """Bitácora diaria de envíos de enlaces preoperacionales por WhatsApp."""
    _name = 'gestion.preoperacional.wa.log'
    _description = 'Historial de Envíos WhatsApp Preoperacional'
    _order = 'create_date desc, id desc'

    config_id = fields.Many2one(
        comodel_name='gestion.preoperacional.wa.config',
        string='Configuración',
        ondelete='set null',
    )
    dispatch_date = fields.Date(string='Fecha Envío', required=True, default=fields.Date.context_today)
    expediente_id = fields.Many2one(
        comodel_name='gestion.vehiculo',
        string='Vehículo',
        required=True,
        ondelete='cascade',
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
    driver_id = fields.Many2one(comodel_name='res.partner', string='Conductor')
    driver_role = fields.Selection(
        selection=[
            ('driver_1', 'Conductor 1'),
            ('driver_2', 'Conductor 2'),
        ],
        string='Rol',
        default='driver_1',
    )
    phone_formatted = fields.Char(string='Teléfono WhatsApp')
    qr_url = fields.Char(string='Enlace Enviado')
    message_body = fields.Text(string='Mensaje')
    state = fields.Selection(
        selection=[
            ('sent', 'Enviado'),
            ('pending_manual', 'Pendiente Manual'),
            ('failed', 'Error / Sin Dato'),
        ],
        string='Estado',
        default='pending_manual',
        required=True,
    )
    api_response = fields.Text(string='Respuesta / Detalle')

    def action_open_wa_web(self):
        """Abre WhatsApp Web con el mensaje prellenado para envío o reenvío manual en 1 clic."""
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
        """Reintenta el envío automático vía API para un registro fallido o pendiente."""
        for rec in self:
            cfg = rec.config_id or self.env['gestion.preoperacional.wa.config'].sudo().search([('active', '=', True)], limit=1)
            if not cfg:
                raise UserError(_('No hay una configuración activa de WhatsApp para reintentar el envío.'))
            status, detail = cfg._send_via_provider(
                phone=rec.phone_formatted,
                message_text=rec.message_body,
                driver_name=rec.driver_id.name if rec.driver_id else '',
                plate=rec.license_plate or '',
                url=rec.qr_url or '',
            )
            rec.write({
                'state': status,
                'api_response': detail,
            })
