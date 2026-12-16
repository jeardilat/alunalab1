# -*- coding: utf-8 -*-
from odoo import api, fields, models


class GestionPlanillaLiquidacion(models.Model):
    """Línea de cálculo tarifario de la Planilla Diaria según el Contrato asignado al vehículo."""
    _name = 'gestion.planilla.liquidacion'
    _description = 'Cálculo de Tarifa en Planilla Diaria'
    _order = 'sequence asc, id asc'

    sequence = fields.Integer(string='Orden', default=10)
    planilla_id = fields.Many2one(
        comodel_name='gestion.planilla',
        string='Planilla Diaria',
        required=True,
        ondelete='cascade',
    )
    contrato_id = fields.Many2one(
        comodel_name='gestion.contrato',
        related='planilla_id.contrato_id',
        store=True,
        readonly=True,
    )
    tarifa_id = fields.Many2one(
        comodel_name='gestion.contrato.tarifa',
        string='Ítem / Tarifa del Contrato',
        required=True,
        domain="[('contrato_id', '=', contrato_id), ('active', '=', True)]",
    )
    billing_mode = fields.Selection(
        related='tarifa_id.billing_mode',
        string='Modalidad',
        readonly=True,
    )
    currency_id = fields.Many2one(
        comodel_name='res.currency',
        related='planilla_id.currency_id',
        readonly=True,
    )

    # Cantidades tomadas de la planilla (o ajustables por línea si hubo varios ítems en el día)
    horas_ordinarias = fields.Float(
        string='Horas Ordinarias',
        compute='_compute_liquidation',
        store=True,
        readonly=False,
        digits=(6, 2),
    )
    horas_especiales = fields.Float(
        string='Horas Especiales',
        compute='_compute_liquidation',
        store=True,
        readonly=False,
        digits=(6, 2),
    )
    horas_extras = fields.Float(
        string='Horas Extras',
        compute='_compute_liquidation',
        store=True,
        readonly=False,
        digits=(6, 2),
    )
    km_recorridos = fields.Float(
        string='Km Recorridos',
        compute='_compute_liquidation',
        store=True,
        readonly=False,
        digits=(10, 1),
    )
    km_excedidos = fields.Float(
        string='Km Extra (> Tope)',
        compute='_compute_liquidation',
        store=True,
        digits=(10, 1),
    )

    # Subtotales calculados con la tarifa del contrato
    valor_base_ordinario = fields.Monetary(
        string='Base / Horas Ordinarias',
        compute='_compute_liquidation',
        store=True,
        currency_field='currency_id',
    )
    valor_especial = fields.Monetary(
        string='Valor Horas Especiales',
        compute='_compute_liquidation',
        store=True,
        currency_field='currency_id',
    )
    valor_extras = fields.Monetary(
        string='Valor Horas Extras',
        compute='_compute_liquidation',
        store=True,
        currency_field='currency_id',
    )
    valor_peajes = fields.Monetary(
        string='Peajes',
        compute='_compute_liquidation',
        store=True,
        currency_field='currency_id',
    )
    valor_km_extra = fields.Monetary(
        string='Valor Km Extra',
        compute='_compute_liquidation',
        store=True,
        currency_field='currency_id',
    )
    subtotal = fields.Monetary(
        string='Subtotal a Facturar',
        compute='_compute_liquidation',
        store=True,
        currency_field='currency_id',
    )

    @api.depends(
        'tarifa_id',
        'planilla_id.horas_trabajadas',
        'planilla_id.horas_ordinarias',
        'planilla_id.horas_extras',
        'planilla_id.km_recorridos',
        'planilla_id.valor_peajes',
        'planilla_id.is_special_trip',
    )
    def _compute_liquidation(self):
        """Aplica las reglas de gestion.contrato.tarifa sobre las horas, km, peajes y flag de trayecto especial."""
        for line in self:
            p = line.planilla_id
            tarifa = line.tarifa_id
            if not tarifa or not p:
                line.horas_ordinarias = 0.0
                line.horas_especiales = 0.0
                line.horas_extras = 0.0
                line.km_recorridos = 0.0
                line.km_excedidos = 0.0
                line.valor_base_ordinario = 0.0
                line.valor_especial = 0.0
                line.valor_extras = 0.0
                line.valor_peajes = 0.0
                line.valor_km_extra = 0.0
                line.subtotal = 0.0
                continue

            if p.is_special_trip:
                ord_hrs = 0.0
                spec_hrs = p.horas_ordinarias or 0.0
            else:
                ord_hrs = p.horas_ordinarias or 0.0
                spec_hrs = 0.0

            ext_hrs = p.horas_extras or 0.0
            total_km = p.km_recorridos or 0.0

            calc = tarifa.compute_trip_liquidation(
                worked_hours=ord_hrs,
                special_hours=spec_hrs,
                extra_hours=ext_hrs,
                total_km=total_km,
            )

            peajes = p.valor_peajes if (p.valor_peajes and p.valor_peajes > 0) else calc['toll_amount']

            base_ord = calc['base_amount'] + calc['normal_hours_amount']
            val_spec = calc['special_hours_amount']
            val_ext = calc['extra_hours_amount']
            val_km = calc['extra_km_amount']

            line.horas_ordinarias = ord_hrs
            line.horas_especiales = spec_hrs
            line.horas_extras = calc['extra_hours']
            line.km_recorridos = total_km
            line.km_excedidos = calc['extra_km']
            line.valor_base_ordinario = base_ord
            line.valor_especial = val_spec
            line.valor_extras = val_ext
            line.valor_peajes = peajes
            line.valor_km_extra = val_km
            line.subtotal = base_ord + val_spec + val_ext + peajes + val_km
