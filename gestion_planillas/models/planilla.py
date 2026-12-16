# -*- coding: utf-8 -*-
import logging
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

from markupsafe import Markup, escape

from odoo import api, Command, fields, models, _
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

# Parámetros ajustables del módulo
COLOMBIA_TZ = ZoneInfo('America/Bogota')
# Si es True, exige que el vehículo tenga un preoperacional válido hoy antes de iniciar planilla
REQUIRE_TODAY_PREOPERACIONAL = True
# Umbral de alerta preventiva (en km) para detectar posibles errores de digitación en un mismo día
MAX_DAILY_KM_WARNING = 1500.0


def format_float_hhmm(float_hours):
    """Convierte horas decimales (ej. 6.5) a texto '06:30'."""
    val = max(0.0, float(float_hours or 0.0))
    hours = int(val)
    minutes = int(round((val - hours) * 60))
    if minutes == 60:
        hours += 1
        minutes = 0
    return f'{hours:02d}:{minutes:02d}'


class GestionPlanilla(models.Model):
    """Planilla Diaria del Conductor con inicio/cierre automático por botones, bloqueo preoperacional y tarifas."""
    _name = 'gestion.planilla'
    _description = 'Planilla Diaria del Conductor'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(
        string='Referencia',
        required=True,
        copy=False,
        default='Nuevo',
        tracking=True,
    )
    date = fields.Date(
        string='Fecha',
        required=True,
        default=lambda self: datetime.now(COLOMBIA_TZ).date(),
        tracking=True,
    )

    # Vehículo, Contrato y Preoperacional vinculado
    expediente_id = fields.Many2one(
        comodel_name='gestion.vehiculo',
        string='Placa / Expediente',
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
        string='Contrato Asignado',
        tracking=True,
        help='Contrato activo del vehículo sobre el cual se calculan las tarifas de facturación.',
    )
    preoperacional_id = fields.Many2one(
        comodel_name='gestion.preoperacional',
        string='Preoperacional del Día',
        readonly=True,
        tracking=True,
    )
    preoperacional_state = fields.Selection(
        related='preoperacional_id.state',
        string='Estado Preoperacional',
        readonly=True,
    )

    # Conductor (ligado directamente a Gestión Contactos) y Supervisor / Coordinador
    driver_vat_input = fields.Char(string='Cédula Conductor', tracking=True)
    contacto_id = fields.Many2one(
        comodel_name='gestion.contacto',
        string='Conductor',
        ondelete='set null',
        tracking=True,
        help='Conductor registrado en el módulo Gestión Contactos.',
    )
    driver_name = fields.Char(
        string='Nombre Conductor',
        compute='_compute_driver_name',
        store=True,
    )
    supervisor_id = fields.Many2one(
        comodel_name='res.users',
        string='Supervisor / Coordinador',
        tracking=True,
    )

    # Estados de la planilla
    state = fields.Selection(
        selection=[
            ('en_curso', 'En Curso (Labor Iniciada)'),
            ('enviada', 'Enviada'),
            ('pendiente_firma', 'Pendiente de Firma'),
            ('firma_aprobada', 'Firma Aprobada'),
            ('anulada', 'Anulada'),
            ('error_firma', 'Error en Firma'),
        ],
        string='Estado',
        default='enviada',
        required=True,
        tracking=True,
    )
    origin = fields.Selection(
        selection=[
            ('web', 'App Web Conductor'),
            ('backend', 'Registro Interno Odoo'),
        ],
        string='Origen',
        default='backend',
        readonly=True,
    )

    # Pestaña 1: Información de Ruta
    hora_inicio = fields.Float(
        string='Hora de Inicio',
        default=6.0,
        tracking=True,
    )
    hora_inicio_str = fields.Char(
        string='Hora Inicio (HH:MM)',
        compute='_compute_time_strings',
    )
    hora_salida = fields.Float(
        string='Hora de Salida',
        default=0.0,
        tracking=True,
    )
    hora_salida_str = fields.Char(
        string='Hora Salida (HH:MM)',
        compute='_compute_time_strings',
    )
    apply_lunch = fields.Boolean(
        string='Descuenta Almuerzo (Contrato)',
        compute='_compute_apply_lunch',
        store=True,
        readonly=False,
        help='Se activa automáticamente si la tarifa del contrato asignado tiene tiempo de almuerzo configurado.',
    )
    km_inicial = fields.Float(
        string='Kilometraje Inicial',
        digits=(12, 0),
        default=0.0,
        tracking=True,
    )
    km_final = fields.Float(
        string='Kilometraje Final',
        digits=(12, 0),
        default=0.0,
        tracking=True,
    )

    # Campos calculados a la derecha de Información de Ruta
    horas_trabajadas = fields.Float(
        string='Horas Trabajadas',
        compute='_compute_route_metrics',
        store=True,
        digits=(6, 2),
    )
    km_recorridos = fields.Float(
        string='Kilómetros Recorridos',
        compute='_compute_route_metrics',
        store=True,
        digits=(12, 0),
    )
    horas_ordinarias = fields.Float(
        string='Horas Ordinarias Registradas',
        compute='_compute_route_metrics',
        store=True,
        digits=(6, 2),
    )
    horas_extras = fields.Float(
        string='Horas Extras (Con base en horas ordinarias)',
        compute='_compute_route_metrics',
        store=True,
        digits=(6, 2),
    )
    valor_peajes = fields.Monetary(
        string='Valor Peajes',
        currency_field='currency_id',
        default=0.0,
        tracking=True,
    )
    is_special_trip = fields.Boolean(
        string='¿Trayecto Especial?',
        default=False,
        tracking=True,
        help='Marca si el recorrido se liquida con tarifa de Hora Especial (nocturna, dominical o festiva).',
    )

    # Pestaña 2: Soportes y Firmas
    driver_signature = fields.Binary(string='Firma del Conductor', attachment=True)
    client_signature = fields.Binary(string='Firma del Usuario / Cliente', attachment=True)
    signer_name = fields.Char(string='Nombre quien firma / recibe')
    signature_error_notes = fields.Text(string='Observación Error en Firma')
    support_attachment_ids = fields.Many2many(
        comodel_name='ir.attachment',
        relation='gestion_planilla_support_att_rel',
        column1='planilla_id',
        column2='attachment_id',
        string='Soportes / Recibos / Evidencias',
    )

    # Pestaña 3: Motivo de anulación
    cancellation_reason = fields.Text(string='Motivo de anulación', tracking=True)
    cancelled_by_id = fields.Many2one(comodel_name='res.users', string='Anulada por', readonly=True)
    cancelled_date = fields.Datetime(string='Fecha de anulación', readonly=True)

    # Cuadro de Cálculo de Tarifas según el Contrato asignado (solo visible en pestaña Información de Ruta)
    liquidacion_ids = fields.One2many(
        comodel_name='gestion.planilla.liquidacion',
        inverse_name='planilla_id',
        string='Cálculo de Tarifas según Contrato',
    )
    currency_id = fields.Many2one(
        comodel_name='res.currency',
        related='company_id.currency_id',
        readonly=True,
    )
    total_liquidado = fields.Monetary(
        string='Total Liquidado',
        compute='_compute_total_liquidado',
        store=True,
        currency_field='currency_id',
    )

    # Observaciones y Compañía
    observations = fields.Text(string='Observaciones')
    company_id = fields.Many2one(
        comodel_name='res.company',
        string='Empresa',
        required=True,
        default=lambda self: self.env.company,
    )

    @api.depends('hora_inicio', 'hora_salida')
    def _compute_time_strings(self):
        for rec in self:
            rec.hora_inicio_str = format_float_hhmm(rec.hora_inicio)
            rec.hora_salida_str = format_float_hhmm(rec.hora_salida) if rec.hora_salida > 0 else 'En curso'

    @api.depends('contacto_id', 'contacto_id.name', 'driver_vat_input')
    def _compute_driver_name(self):
        """Obtiene el nombre del conductor directamente desde Gestión Contactos."""
        for rec in self:
            if rec.contacto_id:
                rec.driver_name = rec.contacto_id.name
            else:
                rec.driver_name = rec.driver_vat_input or _('Sin conductor')

    @api.depends('contrato_id', 'contrato_id.tarifa_ids', 'contrato_id.tarifa_ids.lunch_hours', 'liquidacion_ids.tarifa_id')
    def _compute_apply_lunch(self):
        """Determina automáticamente si aplica descuento de almuerzo según la tarifa del contrato."""
        for rec in self:
            tarifa = rec.liquidacion_ids[:1].tarifa_id or rec.contrato_id.tarifa_ids[:1]
            rec.apply_lunch = bool(tarifa and (tarifa.lunch_hours or 0.0) > 0.0)

    @api.depends(
        'state', 'hora_inicio', 'hora_salida', 'apply_lunch',
        'km_inicial', 'km_final',
        'contrato_id', 'contrato_id.tarifa_ids',
        'liquidacion_ids.tarifa_id', 'liquidacion_ids.tarifa_id.total_hours_day',
        'liquidacion_ids.tarifa_id.lunch_hours',
    )
    def _compute_route_metrics(self):
        """Calcula horas trabajadas (descontando almuerzo si el contrato lo estipula), extras y km."""
        for rec in self:
            km_diff = max(0.0, (rec.km_final or 0.0) - (rec.km_inicial or 0.0)) if (rec.km_final or 0.0) > 0 else 0.0
            rec.km_recorridos = km_diff

            if rec.state == 'en_curso' and not rec.hora_salida:
                rec.horas_trabajadas = 0.0
                rec.horas_ordinarias = 0.0
                rec.horas_extras = 0.0
                continue

            start = rec.hora_inicio or 0.0
            end = rec.hora_salida or 0.0
            gross = (end - start) if end >= start else ((24.0 - start) + end)

            tarifa = rec.liquidacion_ids[:1].tarifa_id or rec.contrato_id.tarifa_ids[:1]
            lunch = (tarifa.lunch_hours if (tarifa and rec.apply_lunch) else 0.0)
            worked = round(max(0.0, gross - lunch), 2)

            std_day_hours = tarifa.total_hours_day if (tarifa and tarifa.total_hours_day > 0) else 8.0
            if worked > std_day_hours:
                ordinarias = round(std_day_hours, 2)
                extras = round(worked - std_day_hours, 2)
            else:
                ordinarias = worked
                extras = 0.0

            rec.horas_trabajadas = worked
            rec.horas_ordinarias = ordinarias
            rec.horas_extras = extras

    @api.depends('liquidacion_ids.subtotal')
    def _compute_total_liquidado(self):
        for rec in self:
            rec.total_liquidado = sum(rec.liquidacion_ids.mapped('subtotal'))

    @api.onchange('expediente_id')
    def _onchange_expediente_id(self):
        """Autocompleta contrato, supervisor, conductor desde Gestión Contactos, odómetro inicial y tarifas."""
        if not self.expediente_id:
            return
        exp = self.expediente_id
        self.contrato_id = exp.contrato_id
        self.supervisor_id = exp.supervisor_id or (exp.contrato_id.supervisor_id if exp.contrato_id else False)
        if exp.driver_1_id:
            contacto = self.env['gestion.contacto'].sudo().search(
                [('partner_id', '=', exp.driver_1_id.id), ('state', '=', 'activo')],
                limit=1,
            )
            if contacto:
                self.contacto_id = contacto
        if exp.vehicle_id and not self.km_inicial:
            self.km_inicial = exp.vehicle_id.odometer or 0.0
        self._load_default_tariff_lines()

    @api.onchange('contrato_id')
    def _onchange_contrato_id(self):
        if self.contrato_id:
            if self.contrato_id.supervisor_id:
                self.supervisor_id = self.contrato_id.supervisor_id
            self._load_default_tariff_lines()

    @api.onchange('km_inicial', 'km_final')
    def _onchange_kilometrajes_alert(self):
        """Muestra alerta inmediata en el formulario interno de Odoo si el kilometraje digitado es inconsistente."""
        if self.km_inicial and self.km_inicial < 0:
            return {
                'warning': {
                    'title': _('Kilometraje Inicial Inválido'),
                    'message': _('El Kilometraje Inicial no puede ser negativo.'),
                }
            }
        if self.expediente_id and self.expediente_id.vehicle_id and self.km_inicial:
            last_odo = self.expediente_id.vehicle_id.odometer or 0.0
            if self.km_inicial < last_odo:
                return {
                    'warning': {
                        'title': _('Kilometraje Inicial Menor al Odómetro'),
                        'message': _(
                            'El Kilometraje Inicial ingresado (%s km) es menor al último odómetro '
                            'registrado del vehículo (%s km).'
                        ) % (int(self.km_inicial), int(last_odo)),
                    }
                }
        if self.km_final and self.km_final < self.km_inicial:
            return {
                'warning': {
                    'title': _('Kilometraje Final Inválido'),
                    'message': _(
                        'El Kilometraje Final (%s km) no puede ser menor al Kilometraje Inicial (%s km).'
                    ) % (int(self.km_final), int(self.km_inicial)),
                }
            }
        if self.km_final and self.km_inicial and (self.km_final - self.km_inicial) > MAX_DAILY_KM_WARNING:
            return {
                'warning': {
                    'title': _('Recorrido Diario Inusualmente Alto'),
                    'message': _(
                        'Estás registrando %s km recorridos en una sola jornada. Verifica que no hayas digitado un número de más.'
                    ) % int(self.km_final - self.km_inicial),
                }
            }

    def _load_default_tariff_lines(self):
        self.ensure_one()
        if not self.contrato_id or not self.contrato_id.tarifa_ids:
            return
        first_tarifa = self.contrato_id.tarifa_ids[:1]
        if first_tarifa.applies_tolls == 'aplica' and not self.valor_peajes:
            self.valor_peajes = first_tarifa.toll_value or 0.0
        if not self.liquidacion_ids:
            self.liquidacion_ids = [Command.create({'tarifa_id': first_tarifa.id})]

    @api.model
    def get_open_shift_today(self, expediente, target_date=None):
        """Busca si el vehículo tiene una jornada iniciada ('en_curso') pendiente de finalizar hoy."""
        if not expediente:
            return self.env['gestion.planilla']
        check_date = target_date or datetime.now(COLOMBIA_TZ).date()
        return self.sudo().search([
            ('expediente_id', '=', expediente.id),
            ('date', '=', check_date),
            ('state', '=', 'en_curso'),
        ], order='id desc', limit=1)

    @api.model
    def check_preoperacional_habilitado(self, expediente, target_date=None):
        """Verifica si el vehículo tiene preoperacional válido hoy en Colombia antes de iniciar labor."""
        if not expediente:
            return False, False, _('No se encontró un vehículo ACTIVO con esa placa.')

        check_date = target_date or datetime.now(COLOMBIA_TZ).date()
        preop = self.env['gestion.preoperacional'].sudo().search([
            ('expediente_id', '=', expediente.id),
            ('inspection_date', '=', check_date),
        ], order='inspection_datetime desc, id desc', limit=1)

        if not preop:
            return (
                False,
                False,
                _('BLOQUEADO: El vehículo %(plate)s no tiene Preoperacional registrado hoy (%(date)s). '
                  'Diligencia primero el Preoperacional para habilitar el inicio de labor.') % {
                    'plate': expediente.license_plate or expediente.display_name,
                    'date': check_date.strftime('%d/%m/%Y'),
                },
            )
        if preop.state == 'no_apto':
            return (
                False,
                preop,
                _('BLOQUEADO: El preoperacional de hoy (%(ref)s) está en estado NO APTO. '
                  'Contacta a tu supervisor antes de iniciar labor.') % {'ref': preop.name},
            )
        return True, preop, _('Preoperacional verificado (%s).') % preop.name

    @api.constrains('km_inicial', 'km_final', 'state')
    def _check_kilometrajes(self):
        """Bloquea el guardado si los kilometrajes son negativos o el final es menor al inicial."""
        for rec in self:
            if rec.km_inicial < 0 or rec.km_final < 0:
                raise ValidationError(_('Los kilometrajes inicial y final no pueden ser negativos.'))
            if rec.state != 'en_curso' and rec.km_final < rec.km_inicial:
                raise ValidationError(
                    _('El Kilometraje Final (%s km) no puede ser menor al Kilometraje Inicial (%s km).') % (
                        int(rec.km_final), int(rec.km_inicial)
                    )
                )
            if rec.km_final > 0 and rec.km_final < rec.km_inicial:
                raise ValidationError(
                    _('El Kilometraje Final (%s km) no puede ser menor al Kilometraje Inicial (%s km).') % (
                        int(rec.km_final), int(rec.km_inicial)
                    )
                )

    @api.model_create_multi
    def create(self, vals_list):
        Expediente = self.env['gestion.vehiculo'].sudo()
        for vals in vals_list:
            exp = Expediente.browse(vals.get('expediente_id'))
            if exp.exists():
                planilla_date = fields.Date.to_date(vals['date']) if vals.get('date') else datetime.now(COLOMBIA_TZ).date()
                ok, preop, msg = self.check_preoperacional_habilitado(exp, target_date=planilla_date)
                if REQUIRE_TODAY_PREOPERACIONAL and not ok:
                    raise ValidationError(msg)
                if preop and not vals.get('preoperacional_id'):
                    vals['preoperacional_id'] = preop.id

                if not vals.get('contrato_id') and exp.contrato_id:
                    vals['contrato_id'] = exp.contrato_id.id
                if not vals.get('supervisor_id'):
                    vals['supervisor_id'] = exp.supervisor_id.id or (exp.contrato_id.supervisor_id.id if exp.contrato_id else False)
                if not vals.get('contacto_id') and exp.driver_1_id:
                    contacto = self.env['gestion.contacto'].sudo().search(
                        [('partner_id', '=', exp.driver_1_id.id), ('state', '=', 'activo')],
                        limit=1,
                    )
                    if contacto:
                        vals['contacto_id'] = contacto.id
                if exp.vehicle_id and not vals.get('km_inicial'):
                    vals['km_inicial'] = exp.vehicle_id.odometer or 0.0

                if not vals.get('name') or vals.get('name') == 'Nuevo':
                    date_str = planilla_date.strftime('%d/%m/%Y')
                    vals['name'] = f'PLA-{exp.license_plate or "SINPLACA"}-{date_str}'

                contrato_id = vals.get('contrato_id')
                if contrato_id and not vals.get('liquidacion_ids'):
                    contrato = self.env['gestion.contrato'].sudo().browse(contrato_id)
                    first_tarifa = contrato.tarifa_ids[:1]
                    if first_tarifa:
                        if first_tarifa.applies_tolls == 'aplica' and 'valor_peajes' not in vals:
                            vals['valor_peajes'] = first_tarifa.toll_value or 0.0
                        vals['liquidacion_ids'] = [Command.create({'tarifa_id': first_tarifa.id})]

        records = super().create(vals_list)
        for rec in records:
            if rec.state != 'en_curso':
                rec._sync_vehicle_odometer()
                if rec.origin == 'web':
                    rec._notify_supervisor_in_odoo()
        return records

    def action_finish_from_portal(self, vals):
        """Finaliza desde la App Web una jornada que estaba 'en_curso', estampando hora de salida y liquidando."""
        self.ensure_one()
        self.sudo().write(vals)
        self._sync_vehicle_odometer()
        self._notify_supervisor_in_odoo()

    def _sync_vehicle_odometer(self):
        Odometer = self.env['fleet.vehicle.odometer'].sudo()
        for rec in self:
            vehicle = rec.vehicle_id
            if vehicle and rec.km_final and rec.km_final > (vehicle.odometer or 0.0):
                try:
                    with self.env.cr.savepoint():
                        Odometer.create({
                            'vehicle_id': vehicle.id,
                            'value': rec.km_final,
                            'date': rec.date or fields.Date.context_today(self),
                        })
                except Exception:
                    _logger.exception('No se pudo actualizar odómetro desde planilla %s', rec.name)

    def _notify_supervisor_in_odoo(self):
        fallback_user = self.env.ref('base.user_admin', raise_if_not_found=False)
        for rec in self:
            supervisor = rec.supervisor_id or fallback_user
            plate = rec.license_plate or _('Sin placa')
            conductor = rec.driver_name or _('Conductor')
            body = Markup(
                '<p><strong>Planilla Diaria finalizada por conductor: %(ref)s</strong><br/>'
                'Vehículo: <b>%(plate)s</b> | Conductor: <b>%(driver)s</b><br/>'
                'Jornada: <b>%(ini)s</b> a <b>%(fin)s</b> (<b>%(hrs).2f h</b> netas) | '
                'Km recorridos: <b>%(km)d km</b> | Liquidación: <b>$ %(total)s</b></p>'
            ) % {
                'ref': escape(rec.name),
                'plate': escape(plate),
                'driver': escape(conductor),
                'ini': escape(rec.hora_inicio_str),
                'fin': escape(rec.hora_salida_str),
                'hrs': rec.horas_trabajadas,
                'km': int(rec.km_recorridos),
                'total': f'{rec.total_liquidado:,.0f}',
            }
            try:
                with self.env.cr.savepoint():
                    post_kwargs = {'body': body, 'subtype_xmlid': 'mail.mt_note'}
                    if supervisor and supervisor.partner_id:
                        post_kwargs['author_id'] = supervisor.partner_id.id
                    rec.sudo().message_post(**post_kwargs)
            except Exception:
                _logger.exception('Error publicando nota Chatter en planilla %s', rec.id)

            if supervisor and supervisor.partner_id and hasattr(self.env['bus.bus'], '_sendone'):
                try:
                    self.env['bus.bus'].sudo()._sendone(
                        supervisor.partner_id,
                        'simple_notification',
                        {
                            'title': _('Planilla Finalizada: %s') % plate,
                            'message': _('%s cerró jornada (%.2f h · %d km).') % (
                                conductor, rec.horas_trabajadas, int(rec.km_recorridos)
                            ),
                            'type': 'info',
                            'sticky': False,
                        },
                    )
                except Exception:
                    _logger.exception('Error enviando bus.bus en planilla %s', rec.id)

    def action_set_pendiente_firma(self):
        for rec in self:
            rec.write({'state': 'pendiente_firma'})

    def action_approve_signature(self):
        for rec in self:
            rec.write({'state': 'firma_aprobada'})
            rec._sync_vehicle_odometer()

    def action_signature_error(self):
        for rec in self:
            rec.write({'state': 'error_firma'})

    def action_cancel_planilla(self):
        for rec in self:
            if not (rec.cancellation_reason or '').strip():
                raise ValidationError(
                    _('Debes escribir el Motivo de anulación en la pestaña "Motivo de anulación" antes de anular la planilla.')
                )
            rec.write({
                'state': 'anulada',
                'cancelled_by_id': self.env.user.id,
                'cancelled_date': fields.Datetime.now(),
            })

    def action_reset_enviada(self):
        for rec in self:
            rec.write({'state': 'enviada'})

    def action_print_planilla(self):
        return self.env.ref('gestion_planillas.action_report_gestion_planilla').report_action(self)

    def action_share_planilla_whatsapp(self):
        self.ensure_one()
        plate = self.license_plate or ''
        base_url = self.expediente_id._get_safe_base_url() if hasattr(self.expediente_id, '_get_safe_base_url') else ''
        url = f'{base_url}/planilla/{plate}' if (base_url and plate) else f'{base_url}/planilla'
        msg = quote(
            _('Hola %(driver)s, abre la App de Planilla Diaria del vehículo %(plate)s en este enlace:\n%(url)s') % {
                'driver': self.driver_name or _('Conductor'),
                'plate': plate,
                'url': url,
            }
        )
        return {
            'type': 'ir.actions.act_url',
            'url': f'https://wa.me/?text={msg}',
            'target': 'new',
        }
