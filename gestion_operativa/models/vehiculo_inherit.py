# -*- coding: utf-8 -*-
import base64
from urllib.parse import quote

from odoo import api, fields, models, _

# Parámetros ajustables para el código QR y el envío por WhatsApp
DEFAULT_PHONE_COUNTRY_CODE = '57'  # Indicativo de Colombia (+57)
QR_IMAGE_SIZE_PX = 280             # Tamaño en píxeles de la imagen QR generada


class GestionVehiculoPreoperacional(models.Model):
    """Conecta cada Expediente Vehicular con sus Preoperacionales, su QR descargable, WhatsApp y bloqueo FUEC."""
    _inherit = 'gestion.vehiculo'

    preoperacional_ids = fields.One2many(
        comodel_name='gestion.preoperacional',
        inverse_name='expediente_id',
        string='Historial de Preoperacionales',
    )
    preoperacional_count = fields.Integer(
        string='Preoperacionales',
        compute='_compute_preoperacional_count',
    )
    last_preoperacional_id = fields.Many2one(
        comodel_name='gestion.preoperacional',
        string='Último Preoperacional',
        compute='_compute_last_preoperacional',
        store=True,
    )
    last_preoperacional_state = fields.Selection(
        related='last_preoperacional_id.state',
        string='Estado Último Preoperacional',
        store=True,
        readonly=True,
    )
    preoperacional_qr_url = fields.Char(
        string='Enlace Preoperacional',
        compute='_compute_preoperacional_qr_url',
        help='Enlace directo al formulario móvil con la placa prellenada.',
    )
    preoperacional_qr_image = fields.Binary(
        string='Código QR Preoperacional',
        compute='_compute_preoperacional_qr_image',
        help='Imagen QR generada automáticamente para escanear desde el celular o imprimir en cabina.',
    )

    def _get_safe_base_url(self):
        """Obtiene la URL base de Odoo de forma compatible con Odoo 19 y Odoo 20."""
        if self and hasattr(self[0], 'get_base_url'):
            base_url = self[0].get_base_url()
            if base_url:
                return base_url.rstrip('/')

        icp = self.env['ir.config_parameter'].sudo()
        if hasattr(icp, 'get_str'):
            return (icp.get_str('web.base.url') or '').rstrip('/')
        if hasattr(icp, 'get_param'):
            return (icp.get_param('web.base.url', '') or '').rstrip('/')

        param = icp.search([('key', '=', 'web.base.url')], limit=1)
        return (param.value or '').rstrip('/')

    @api.depends('preoperacional_ids')
    def _compute_preoperacional_count(self):
        for rec in self:
            rec.preoperacional_count = len(rec.preoperacional_ids)

    @api.depends('preoperacional_ids', 'preoperacional_ids.state', 'preoperacional_ids.inspection_datetime')
    def _compute_last_preoperacional(self):
        for rec in self:
            rec.last_preoperacional_id = rec.preoperacional_ids[:1]

    @api.depends('license_plate')
    def _compute_preoperacional_qr_url(self):
        """Construye la URL directa del formulario móvil prellenada con la placa del vehículo."""
        base_url = self._get_safe_base_url()
        for rec in self:
            clean_plate = ''.join(ch for ch in (rec.license_plate or '').upper() if ch.isalnum())
            if base_url and clean_plate:
                rec.preoperacional_qr_url = f'{base_url}/preoperacional/{clean_plate}'
            elif clean_plate:
                rec.preoperacional_qr_url = f'/preoperacional/{clean_plate}'
            else:
                rec.preoperacional_qr_url = False

    @api.depends('preoperacional_qr_url')
    def _compute_preoperacional_qr_image(self):
        """Genera la imagen PNG del código QR usando el generador nativo de Odoo (sin librerías externas)."""
        Report = self.env['ir.actions.report']
        for rec in self:
            if not rec.preoperacional_qr_url:
                rec.preoperacional_qr_image = False
                continue
            try:
                png_bytes = Report.barcode(
                    'QR',
                    rec.preoperacional_qr_url,
                    width=QR_IMAGE_SIZE_PX,
                    height=QR_IMAGE_SIZE_PX,
                    quiet=1,
                )
                rec.preoperacional_qr_image = base64.b64encode(png_bytes)
            except Exception:
                rec.preoperacional_qr_image = False

    def _format_whatsapp_phone(self, raw_phone):
        """Limpia el número telefónico y antepone el indicativo de país si tiene 10 dígitos."""
        digits = ''.join(ch for ch in (raw_phone or '') if ch.isdigit())
        if not digits:
            return ''
        if len(digits) == 10 and not digits.startswith(DEFAULT_PHONE_COUNTRY_CODE):
            digits = f'{DEFAULT_PHONE_COUNTRY_CODE}{digits}'
        return digits

    def action_share_preoperacional_whatsapp(self):
        """Abre WhatsApp con el mensaje y enlace directo del preoperacional listo para enviar al Conductor 1."""
        self.ensure_one()
        plate = self.license_plate or self.display_name
        url = self.preoperacional_qr_url or f'{self._get_safe_base_url()}/preoperacional'
        driver = self.driver_1_id
        driver_phone = self._format_whatsapp_phone(
            getattr(driver, 'mobile', False) or getattr(driver, 'phone', False)
        ) if driver else ''

        message = _(
            'Hola%(driver_greet)s, por favor diligencia el preoperacional diario del vehículo %(plate)s '
            'antes de iniciar ruta en este enlace:\n%(url)s'
        ) % {
            'driver_greet': f' {driver.name}' if driver else '',
            'plate': plate,
            'url': url,
        }
        encoded_msg = quote(message)
        wa_url = f'https://wa.me/{driver_phone}?text={encoded_msg}' if driver_phone else f'https://wa.me/?text={encoded_msg}'

        return {
            'type': 'ir.actions.act_url',
            'url': wa_url,
            'target': 'new',
        }

    def action_print_preoperacional_qr(self):
        """Descarga el PDF del Sticker QR listo para imprimir y pegar en la cabina del vehículo."""
        return self.env.ref('gestion_operativa.action_report_vehiculo_qr_sticker').report_action(self)

    def action_open_preoperacionales(self):
        """Abre el historial de inspecciones preoperacionales de este vehículo."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Preoperacionales — %s') % (self.license_plate or self.display_name),
            'res_model': 'gestion.preoperacional',
            'view_mode': 'list,kanban,form',
            'domain': [('expediente_id', '=', self.id)],
            'context': {'default_expediente_id': self.id},
            'target': 'current',
        }

    def check_preoperacional_fuec_block(self):
        """
        Verifica si este vehículo está bloqueado para generar FUEC por un preoperacional en estado No Apto.
        Devuelve (is_blocked: bool, message: str).
        """
        self.ensure_one()
        last_preop = self.env['gestion.preoperacional'].sudo().search(
            [('expediente_id', '=', self.id)],
            order='inspection_datetime desc, id desc',
            limit=1,
        )
        if last_preop and last_preop.blocks_fuec:
            msg = _(
                'No se puede generar ni activar un FUEC para el vehículo %(plate)s porque su último '
                'preoperacional (%(ref)s del %(date)s) está en estado NO APTO (Bloqueado).\n\n'
                'Fallas críticas reportadas:\n%(fails)s\n\n'
                'El supervisor debe resolver la novedad en Gestión Operativa > Preoperacionales.'
            ) % {
                'plate': self.license_plate or self.display_name,
                'ref': last_preop.name,
                'date': last_preop.inspection_date.strftime('%d/%m/%Y') if last_preop.inspection_date else '',
                'fails': last_preop.failed_items_summary or _('Revisar detalle del preoperacional.'),
            }
            return True, msg
        return False, ''
