# -*- coding: utf-8 -*-
from odoo import api, fields, models, _

from .planilla import format_float_hhmm


class GestionPlanillaLiquidacion(models.Model):
    """Fila única y dinámica de ítem/liquidación en Planilla Diaria con soporte Sumar (+), Mermar (-) y hora exacta."""
    _name = 'gestion.planilla.liquidacion'
    _description = 'Ítem y Liquidación de Planilla Diaria'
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
        string='Ítem del Contrato',
        required=True,
        domain="[('contrato_id', '=', contrato_id), ('active', '=', True)]",
    )
    item_role = fields.Selection(
        related='tarifa_id.item_role',
        string='Tipo de Cálculo',
        readonly=True,
    )
    operation_type = fields.Selection(
        related='tarifa_id.operation_type',
        string='Operación',
        store=True,
        readonly=True,
    )
    currency_id = fields.Many2one(
        comodel_name='res.currency',
        related='planilla_id.currency_id',
        readonly=True,
    )

    momento_registrado = fields.Selection(
        selection=[
            ('manual', 'Cálculo Contrato'),
            ('inicio', 'Al Iniciar Labor'),
            ('en_jornada', 'Durante la Jornada'),
            ('fin', 'Al Finalizar Labor'),
        ],
        string='Momento',
        default='manual',
        required=True,
    )
    hora_registro = fields.Float(
        string='Hora Registro',
        default=0.0,
        help='Hora oficial Colombia en la que el conductor registró este ítem en la App.',
    )
    hora_registro_str = fields.Char(
        string='Hora (HH:MM)',
        compute='_compute_hora_registro_str',
    )
    aplica = fields.Selection(
        selection=[
            ('aplica', 'Aplica'),
            ('no_aplica', 'No Aplica'),
        ],
        string='Estado',
        default='aplica',
        required=True,
    )
    cantidad = fields.Float(
        string='Cant. / Horas / Km',
        compute='_compute_liquidation',
        store=True,
        readonly=False,
        digits=(10, 2),
    )
    valor_reportado = fields.Monetary(
        string='Valor Reportado',
        currency_field='currency_id',
        default=0.0,
    )
    valor_unitario = fields.Monetary(
        string='Valor Unitario',
        compute='_compute_liquidation',
        store=True,
        readonly=False,
        currency_field='currency_id',
    )
    detalle_reportado = fields.Char(string='Detalle / Nota')
    display_portal_summary = fields.Char(
        string='Resumen Portal',
        compute='_compute_display_portal_summary',
    )
    subtotal = fields.Monetary(
        string='Subtotal',
        compute='_compute_liquidation',
        store=True,
        currency_field='currency_id',
    )

    @api.depends('hora_registro')
    def _compute_hora_registro_str(self):
        for rec in self:
            rec.hora_registro_str = format_float_hhmm(rec.hora_registro) if rec.hora_registro > 0 else '—'

    @api.depends('tarifa_id.portal_input_type', 'aplica', 'valor_reportado', 'detalle_reportado', 'hora_registro_str')
    def _compute_display_portal_summary(self):
        for rec in self:
            in_type = rec.tarifa_id.portal_input_type if rec.tarifa_id else 'aplica_no_aplica'
            if rec.aplica == 'no_aplica':
                base = _('No Aplica')
            elif in_type == 'texto':
                base = rec.detalle_reportado or '—'
            elif in_type == 'valor_numerico':
                base = f'{rec.valor_reportado:,.0f}'
            elif in_type == 'aplica_y_valor':
                parts = [_('Aplica')]
                if rec.valor_reportado:
                    parts.append(f'${rec.valor_reportado:,.0f}')
                if rec.detalle_reportado:
                    parts.append(rec.detalle_reportado)
                base = ' · '.join(parts)
            else:
                base = _('Aplica')

            if rec.hora_registro > 0:
                rec.display_portal_summary = f'{base} ({rec.hora_registro_str})'
            else:
                rec.display_portal_summary = base

    @api.depends(
        'tarifa_id',
        'tarifa_id.item_role',
        'tarifa_id.operation_type',
        'tarifa_id.unit_value',
        'aplica',
        'valor_reportado',
        'planilla_id.horas_ordinarias',
        'planilla_id.horas_extras',
        'planilla_id.km_recorridos',
        'planilla_id.is_special_trip',
        'planilla_id.contrato_id.tarifa_ids.item_role',
        'planilla_id.contrato_id.tarifa_ids.unit_value',
    )
    def _compute_liquidation(self):
        """Calcula cantidad, valor unitario y subtotal aplicando el signo (+ Sumar, - Mermar, 0 Informativo)."""
        for line in self:
            p = line.planilla_id
            tarifa = line.tarifa_id
            if not tarifa or not p or line.aplica == 'no_aplica':
                line.cantidad = 0.0
                line.valor_unitario = 0.0
                line.subtotal = 0.0
                continue

            role = tarifa.item_role
            op = tarifa.operation_type or 'sumar'
            sign = 1.0 if op == 'sumar' else (-1.0 if op == 'mermar' else 0.0)
            unit = tarifa.unit_value or 0.0
            qty = 0.0

            if role == 'hora_ordinaria':
                qty = 0.0 if p.is_special_trip else (p.horas_ordinarias or 0.0)
            elif role == 'hora_especial':
                qty = (p.horas_ordinarias or 0.0) if p.is_special_trip else 0.0
            elif role == 'hora_extra':
                qty = p.horas_extras or 0.0
            elif role == 'tarifa_fija':
                qty = 1.0
            elif role == 'km_extra':
                tope = p.contrato_id.get_param_km_threshold() if p.contrato_id else 0.0
                km_tot = p.km_recorridos or 0.0
                qty = round(max(0.0, km_tot - tope), 2) if (tope > 0 and km_tot > tope) else 0.0
            elif role == 'concepto_valor':
                qty = 1.0
                unit = line.valor_reportado if (line.valor_reportado and line.valor_reportado > 0) else unit
            elif role == 'descuento_tiempo':
                # Descuenta horas en _compute_route_metrics; en la fila mostramos las horas descontadas sin sumar pesos
                qty = unit
                unit = 0.0
                sign = 0.0
            else:
                qty = 0.0
                unit = 0.0
                sign = 0.0

            line.cantidad = qty
            line.valor_unitario = unit
            line.subtotal = round(sign * qty * unit, 2)
