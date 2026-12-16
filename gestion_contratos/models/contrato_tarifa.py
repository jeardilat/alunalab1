# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class GestionContratoTarifa(models.Model):
    """Línea tarifaria por contrato para liquidación de planillas diarias y facturación."""
    _name = 'gestion.contrato.tarifa'
    _description = 'Ítem y Tarifa de Facturación del Contrato'
    _order = 'sequence asc, id asc'

    sequence = fields.Integer(string='Orden', default=10)
    contrato_id = fields.Many2one(
        comodel_name='gestion.contrato',
        string='Contrato',
        required=True,
        ondelete='cascade',
    )
    code = fields.Char(string='Código', help='Código interno del ítem o ruta (ej. TAR-01).')
    name = fields.Char(
        string='Ítem / Descripción del Servicio',
        required=True,
        help='Ej. Servicio Camioneta 4x4 Turno Diurno, Ruta Empresarial, etc.',
    )
    vehicle_type_label = fields.Char(
        string='Tipo / Clase de Vehículo',
        help='Clase de vehículo a la que aplica esta tarifa (ej. Camioneta, Buseta, Van).',
    )
    billing_mode = fields.Selection(
        selection=[
            ('por_hora', 'Por Hora (Horas Día × Precio Hora)'),
            ('dia_mas_extras', 'Jornada Base Día + Horas Extras'),
            ('trayecto_fijo', 'Servicio / Trayecto Fijo'),
        ],
        string='Modalidad de Cobro',
        required=True,
        default='por_hora',
    )

    # Horarios y cálculo de horas diarias
    start_time = fields.Float(
        string='Hora Inicio',
        default=6.0,
        help='Hora de inicio de la jornada (formato 24h, ej. 06:00).',
    )
    end_time = fields.Float(
        string='Hora Final',
        default=18.0,
        help='Hora de finalización de la jornada (formato 24h, ej. 18:00).',
    )
    lunch_hours = fields.Float(
        string='Tiempo Almuerzo',
        default=1.0,
        help='Tiempo de almuerzo a descontar del total de horas (ej. 01:00 = 1 hora).',
    )
    total_hours_day = fields.Float(
        string='Total Horas Día',
        compute='_compute_total_hours_day',
        store=True,
        readonly=False,
        digits=(6, 2),
        help='Total horas netas por día: (Hora Final - Hora Inicio) - Tiempo Almuerzo. Puede ajustarse manualmente si es jornada pactada.',
    )

    # Valores monetarios
    currency_id = fields.Many2one(
        comodel_name='res.currency',
        related='contrato_id.company_id.currency_id',
        readonly=True,
    )
    base_day_value = fields.Monetary(
        string='Valor Base Día / Trayecto',
        currency_field='currency_id',
        default=0.0,
        help='Aplica cuando la modalidad es Jornada Base Día + Extras o Servicio/Trayecto Fijo.',
    )
    price_hour = fields.Monetary(
        string='Precio Hora Normal',
        currency_field='currency_id',
        default=0.0,
    )
    price_special_hour = fields.Monetary(
        string='Precio Hora Especial',
        currency_field='currency_id',
        default=0.0,
        help='Valor de hora nocturna, dominical o festiva.',
    )
    price_extra_hour = fields.Monetary(
        string='Precio Hora Extra',
        currency_field='currency_id',
        default=0.0,
        help='Valor de cada hora adicional que supere el Total Horas Día.',
    )

    # Peajes
    applies_tolls = fields.Selection(
        selection=[
            ('no_aplica', 'No Aplica'),
            ('aplica', 'Sí Aplica'),
        ],
        string='Peajes',
        required=True,
        default='no_aplica',
    )
    toll_value = fields.Monetary(
        string='Valor Peajes',
        currency_field='currency_id',
        default=0.0,
        help='Valor de peajes a cobrar cuando Peajes = Sí Aplica.',
    )

    # Kilómetros y tope
    km_threshold = fields.Float(
        string='Tope Km Incluidos',
        digits=(10, 1),
        default=0.0,
        help='Cantidad de kilómetros incluidos en el servicio base. Después de este tope se liquida el valor adicional por km.',
    )
    price_extra_km = fields.Monetary(
        string='Valor Km Después del Tope',
        currency_field='currency_id',
        default=0.0,
        help='Tarifa cobrada por cada kilómetro recorrido por encima del Tope Km Incluidos.',
    )

    # Resumen estimado del día base
    estimated_day_total = fields.Monetary(
        string='Estimado Base Día',
        compute='_compute_estimated_day_total',
        currency_field='currency_id',
        help='Cálculo referencial de un día estándar según la modalidad configurada + peajes si aplican.',
    )
    notes = fields.Char(string='Observaciones del Ítem')
    active = fields.Boolean(string='Activo', default=True)

    @api.depends('start_time', 'end_time', 'lunch_hours')
    def _compute_total_hours_day(self):
        """Calcula automáticamente el total de horas netas del día descontando el tiempo de almuerzo."""
        for rec in self:
            start = rec.start_time or 0.0
            end = rec.end_time or 0.0
            lunch = rec.lunch_hours or 0.0
            if end >= start:
                gross = end - start
            else:
                gross = (24.0 - start) + end
            rec.total_hours_day = round(max(0.0, gross - lunch), 2)

    @api.onchange('applies_tolls')
    def _onchange_applies_tolls(self):
        """Limpia el valor de peajes si se marca No Aplica."""
        for rec in self:
            if rec.applies_tolls != 'aplica':
                rec.toll_value = 0.0

    @api.depends('billing_mode', 'total_hours_day', 'price_hour', 'base_day_value', 'applies_tolls', 'toll_value')
    def _compute_estimated_day_total(self):
        """Calcula el valor estimado de un día base para verificación visual en el contrato."""
        for rec in self:
            if rec.billing_mode == 'por_hora':
                base = (rec.total_hours_day or 0.0) * (rec.price_hour or 0.0)
            else:
                base = rec.base_day_value or 0.0
            tolls = (rec.toll_value or 0.0) if rec.applies_tolls == 'aplica' else 0.0
            rec.estimated_day_total = base + tolls

    @api.constrains('start_time', 'end_time', 'lunch_hours', 'km_threshold')
    def _check_positive_values(self):
        """Valida rangos coherentes de horas y topes."""
        for rec in self:
            if rec.start_time < 0 or rec.start_time > 24 or rec.end_time < 0 or rec.end_time > 24:
                raise ValidationError(_('Las horas de inicio y fin deben estar entre 00:00 y 24:00.'))
            if rec.lunch_hours < 0:
                raise ValidationError(_('El tiempo de almuerzo no puede ser negativo.'))
            if rec.km_threshold < 0:
                raise ValidationError(_('El tope de kilómetros incluidos no puede ser negativo.'))

    def compute_trip_liquidation(self, worked_hours=0.0, special_hours=0.0, extra_hours=0.0, total_km=0.0):
        """
        Motor de cálculo listo para ser invocado desde el futuro módulo de Planillas Diarias del Conductor.
        Devuelve un diccionario con todos los conceptos liquidados para guardar en la planilla y en el vehículo.
        """
        self.ensure_one()
        worked_hours = max(0.0, float(worked_hours or 0.0))
        special_hours = max(0.0, float(special_hours or 0.0))
        extra_hours = max(0.0, float(extra_hours or 0.0))
        total_km = max(0.0, float(total_km or 0.0))

        base_amount = 0.0
        normal_hours_amount = 0.0
        auto_extra_hours = extra_hours

        if self.billing_mode == 'por_hora':
            if auto_extra_hours == 0.0 and self.total_hours_day > 0 and worked_hours > self.total_hours_day:
                auto_extra_hours = round(worked_hours - self.total_hours_day, 2)
                billable_normal = self.total_hours_day
            else:
                billable_normal = worked_hours
            normal_hours_amount = billable_normal * (self.price_hour or 0.0)
        elif self.billing_mode == 'dia_mas_extras':
            base_amount = self.base_day_value or 0.0
            if auto_extra_hours == 0.0 and self.total_hours_day > 0 and worked_hours > self.total_hours_day:
                auto_extra_hours = round(worked_hours - self.total_hours_day, 2)
        else:
            base_amount = self.base_day_value or 0.0

        special_hours_amount = special_hours * (self.price_special_hour or 0.0)
        extra_hours_amount = auto_extra_hours * (self.price_extra_hour or 0.0)
        toll_amount = (self.toll_value or 0.0) if self.applies_tolls == 'aplica' else 0.0

        extra_km = 0.0
        if self.km_threshold > 0 and total_km > self.km_threshold:
            extra_km = round(total_km - self.km_threshold, 2)
        extra_km_amount = extra_km * (self.price_extra_km or 0.0)

        total_amount = (
            base_amount
            + normal_hours_amount
            + special_hours_amount
            + extra_hours_amount
            + toll_amount
            + extra_km_amount
        )

        return {
            'base_amount': base_amount,
            'normal_hours_amount': normal_hours_amount,
            'special_hours_amount': special_hours_amount,
            'extra_hours': auto_extra_hours,
            'extra_hours_amount': extra_hours_amount,
            'toll_amount': toll_amount,
            'extra_km': extra_km,
            'extra_km_amount': extra_km_amount,
            'total_amount': total_amount,
        }
