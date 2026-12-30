# -*- coding: utf-8 -*-
from markupsafe import Markup, escape

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


def _format_hours_hhmm(hours_float):
    """Convierte un valor float en horas (ej. 8.5) a texto legible '08:30 h'."""
    total_minutes = int(round(max(hours_float or 0.0, 0.0) * 60))
    hrs, mins = divmod(total_minutes, 60)
    return f'{hrs:02d}:{mins:02d} h'


class GestionContratoRouteHoursInherit(models.Model):
    """Agrega la duración estimada del recorrido en el Contrato para controlar la exigencia de Segundo Conductor."""
    _inherit = 'gestion.contrato'

    estimated_route_hours = fields.Float(
        string='Duración Estimada del Recorrido (Horas)',
        default=0.0,
        tracking=True,
        help='Duración estimada origen-destino del recorrido en horas (formato HH:MM). '
             'Si supera el límite configurado en Ajustes FUEC (por defecto 08:00 h), '
             'todos los FUEC de este contrato exigirán Segundo Conductor asignado y habilitarán '
             'la pestaña y alertas de Jornadas y Descansos.',
    )

    @api.constrains('estimated_route_hours')
    def _check_estimated_route_hours(self):
        for rec in self:
            if rec.estimated_route_hours < 0.0:
                raise ValidationError(_('La duración estimada del recorrido no puede ser negativa.'))


class FuecDriverRestLog(models.Model):
    """
    Registro de Jornadas y Descansos de Conductores dentro de cada FUEC.
    Solo aplica cuando el contrato supera el límite de horas configurado en Ajustes FUEC.
    Funciona en modo solo alertas: calcula horas conducidas y descansadas y avisa si
    algún descanso está por debajo del parámetro configurable de la empresa (inicialmente 8:00 h).
    """
    _name = 'fuec.driver.rest'
    _description = 'Control de Jornada y Descanso del Conductor en FUEC'
    _order = 'shift_start desc, id desc'

    fuec_id = fields.Many2one(
        comodel_name='fuec.fuec',
        string='FUEC',
        required=True,
        ondelete='cascade',
        index=True,
    )
    company_id = fields.Many2one(
        comodel_name='res.company',
        related='fuec_id.company_id',
        store=True,
        readonly=True,
    )
    driver_role = fields.Selection(
        selection=[
            ('conductor_1', 'Conductor 1 (Principal)'),
            ('conductor_2', 'Conductor 2 (Relevo / Apoyo)'),
        ],
        string='Rol del Conductor',
        required=True,
        default='conductor_1',
    )
    driver_id = fields.Many2one(
        comodel_name='res.partner',
        string='Conductor',
        compute='_compute_driver_id',
        store=True,
        readonly=False,
        required=True,
    )
    shift_start = fields.Datetime(
        string='Inicio Jornada',
    )
    shift_end = fields.Datetime(
        string='Fin Jornada',
    )
    driving_hours = fields.Float(
        string='Horas Conducción',
        compute='_compute_driving_hours',
        store=True,
        readonly=False,
        help='Se calcula automáticamente con Inicio y Fin de Jornada, o puedes digitarlo en formato HH:MM.',
    )
    rest_start = fields.Datetime(
        string='Inicio Descanso',
    )
    rest_end = fields.Datetime(
        string='Fin Descanso',
    )
    rest_hours = fields.Float(
        string='Horas Descanso',
        compute='_compute_rest_hours',
        store=True,
        readonly=False,
        help='Se calcula automáticamente con Inicio y Fin de Descanso, o puedes digitarlo en formato HH:MM.',
    )
    notes = fields.Char(
        string='Observaciones / Lugar de Relevo',
    )
    alert_state = fields.Selection(
        selection=[
            ('ok', 'En Regla'),
            ('warning', 'Alerta'),
        ],
        string='Estado',
        compute='_compute_alert_status',
    )
    alert_message = fields.Char(
        string='Detalle de Alerta',
        compute='_compute_alert_status',
    )

    @api.depends('driver_role', 'fuec_id.driver_1_id', 'fuec_id.driver_2_id')
    def _compute_driver_id(self):
        for rec in self:
            if not rec.fuec_id:
                continue
            if rec.driver_role == 'conductor_1' and rec.fuec_id.driver_1_id:
                rec.driver_id = rec.fuec_id.driver_1_id
            elif rec.driver_role == 'conductor_2' and rec.fuec_id.driver_2_id:
                rec.driver_id = rec.fuec_id.driver_2_id

    @api.depends('shift_start', 'shift_end')
    def _compute_driving_hours(self):
        for rec in self:
            if rec.shift_start and rec.shift_end and rec.shift_end >= rec.shift_start:
                delta = rec.shift_end - rec.shift_start
                rec.driving_hours = round(delta.total_seconds() / 3600.0, 2)

    @api.depends('rest_start', 'rest_end')
    def _compute_rest_hours(self):
        for rec in self:
            if rec.rest_start and rec.rest_end and rec.rest_end >= rec.rest_start:
                delta = rec.rest_end - rec.rest_start
                rec.rest_hours = round(delta.total_seconds() / 3600.0, 2)

    @api.constrains('shift_start', 'shift_end', 'rest_start', 'rest_end', 'driving_hours', 'rest_hours')
    def _check_valid_intervals(self):
        for rec in self:
            if rec.shift_start and rec.shift_end and rec.shift_end < rec.shift_start:
                raise ValidationError(_('La hora de Fin de Jornada no puede ser anterior al Inicio de Jornada.'))
            if rec.rest_start and rec.rest_end and rec.rest_end < rec.rest_start:
                raise ValidationError(_('La hora de Fin de Descanso no puede ser anterior al Inicio de Descanso.'))
            if rec.driving_hours < 0.0 or rec.rest_hours < 0.0:
                raise ValidationError(_('Las horas de conducción y descanso no pueden ser negativas.'))

    @api.depends(
        'driving_hours',
        'rest_hours',
        'company_id.fuec_max_single_driver_hours',
        'company_id.fuec_min_driver_rest_hours',
    )
    def _compute_alert_status(self):
        for rec in self:
            company = rec.company_id or rec.fuec_id.company_id or self.env.company
            max_drive = company.fuec_max_single_driver_hours or 8.0
            min_rest = company.fuec_min_driver_rest_hours or 8.0
            msgs = []

            if rec.driving_hours > max_drive:
                msgs.append(
                    _('Jornada continua (%(actual)s) supera el máximo configurado (%(limit)s).') % {
                        'actual': _format_hours_hhmm(rec.driving_hours),
                        'limit': _format_hours_hhmm(max_drive),
                    }
                )
            if rec.rest_hours <= 0.0:
                msgs.append(
                    _('Sin horas de descanso registradas (mínimo recomendado: %(min)s).') % {
                        'min': _format_hours_hhmm(min_rest),
                    }
                )
            elif rec.rest_hours < min_rest:
                msgs.append(
                    _('Descanso insuficiente (%(actual)s < %(min)s configuradas).') % {
                        'actual': _format_hours_hhmm(rec.rest_hours),
                        'min': _format_hours_hhmm(min_rest),
                    }
                )

            if msgs:
                rec.alert_state = 'warning'
                rec.alert_message = ' | '.join(msgs)
            else:
                rec.alert_state = 'ok'
                rec.alert_message = _('Descanso y jornada dentro de los parámetros.')


class FuecDriversAndRestInherit(models.Model):
    """
    Extiende fuec.fuec para:
    1) Exigir Segundo Conductor obligatorio si la duración del contrato supera el parámetro de empresa (> 8:00 h).
    2) Validar también la Licencia de Conducción del Conductor 2 en alertas y bloqueos del FUEC.
    3) Mostrar la pestaña y alertas de Jornadas y Descansos ÚNICAMENTE cuando el contrato supera dicho límite.
    """
    _inherit = 'fuec.fuec'

    estimated_route_hours = fields.Float(
        string='Duración Estimada del Recorrido',
        related='contrato_id.estimated_route_hours',
        readonly=True,
    )
    requires_second_driver = fields.Boolean(
        string='Requiere Segundo Conductor (> Límite)',
        compute='_compute_requires_second_driver',
    )
    driver_rest_ids = fields.One2many(
        comodel_name='fuec.driver.rest',
        inverse_name='fuec_id',
        string='Registro de Jornadas y Descansos',
    )
    rest_alert_state = fields.Selection(
        selection=[
            ('none', 'Sin alertas'),
            ('ok', 'Descansos en regla'),
            ('warning', 'Alerta de descansos'),
        ],
        string='Estado de Descansos',
        compute='_compute_rest_alerts',
    )
    rest_alert_html = fields.Html(
        string='Alertas de Jornada y Descanso',
        compute='_compute_rest_alerts',
        sanitize=False,
    )

    @api.depends('contrato_id.estimated_route_hours', 'company_id.fuec_max_single_driver_hours')
    def _compute_requires_second_driver(self):
        for rec in self:
            company = rec.company_id or self.env.company
            limit_h = company.fuec_max_single_driver_hours or 8.0
            rec.requires_second_driver = bool((rec.estimated_route_hours or 0.0) > limit_h)

    # -------------------------------------------------------------------------
    # 1. VALIDACIÓN DE LICENCIA CONDUCTOR 2 EN _collect_all_alerts()
    # -------------------------------------------------------------------------
    def _collect_all_alerts(self, expediente):
        """Extiende las alertas del FUEC para incluir también la vigencia de la licencia del Conductor 2."""
        alerts = list(super()._collect_all_alerts(expediente))
        if not expediente:
            return alerts

        driver_2 = self.driver_2_id or getattr(expediente, 'driver_2_id', False)
        if driver_2:
            lic2_exp = getattr(expediente, 'driver_2_license_expiration', False)
            driver2_name = driver_2.name or _('Conductor 2')
            if not lic2_exp:
                alerts.append(
                    _('SIN FECHA: Licencia de conducción del Conductor 2 (%(driver)s) no tiene fecha de vigencia registrada.',
                      driver=driver2_name)
                )
            else:
                today = fields.Date.context_today(self)
                delta_days = (lic2_exp - today).days
                if delta_days < 0:
                    alerts.append(
                        _('VENCIDO: Licencia de conducción del Conductor 2 (%(driver)s) venció el %(date)s.',
                          driver=driver2_name,
                          date=lic2_exp.strftime('%d/%m/%Y'))
                    )
                elif 0 <= delta_days <= self.LICENSE_ALERT_DAYS:
                    alerts.append(
                        _('PRÓXIMO A VENCER: Licencia de conducción del Conductor 2 (%(driver)s) vence en %(days)s días (%(date)s).',
                          driver=driver2_name,
                          days=delta_days,
                          date=lic2_exp.strftime('%d/%m/%Y'))
                    )
        return alerts

    @api.depends(
        'vehicle_id',
        'driver_2_id',
        'expediente_id',
        'expediente_id.state',
        'expediente_id.driver_1_id',
        'expediente_id.driver_1_license_expiration',
        'expediente_id.driver_2_id',
        'expediente_id.driver_2_license_expiration',
        'expediente_id.documento_ids.expiration_date',
        'expediente_id.documento_ids.status',
    )
    def _compute_expiration_alerts(self):
        return super()._compute_expiration_alerts()

    # -------------------------------------------------------------------------
    # 2. BLOQUEO DE SEGUNDO CONDUCTOR PARA RECORRIDOS > LÍMITE CONFIGURADO (8 H)
    # -------------------------------------------------------------------------
    def _validate_second_driver_requirement(self):
        """Bloquea la emisión/activación si el contrato supera el máximo de horas con 1 solo conductor y falta Conductor 2."""
        for rec in self:
            if rec.state in ('cancelled', 'expired', 'relevado'):
                continue
            company = rec.company_id or self.env.company
            limit_h = company.fuec_max_single_driver_hours or 8.0
            route_h = rec.estimated_route_hours or 0.0

            if route_h > limit_h and not rec.driver_2_id:
                plate = rec.license_plate or (rec.vehicle_id.display_name if rec.vehicle_id else _('sin placa'))
                raise ValidationError(
                    _('SEGUNDO CONDUCTOR OBLIGATORIO (Art. 6 Res. 315/2013): El contrato "%(contract)s" '
                      'tiene una duración estimada de %(route)s, superior al máximo permitido con un solo conductor '
                      '(%(limit)s).\n\n'
                      'Asigna un Segundo Conductor al vehículo %(plate)s en Flota / Expediente Vehicular '
                      'antes de continuar.') % {
                        'contract': rec.contrato_id.display_name if rec.contrato_id else _('Contrato'),
                        'route': _format_hours_hhmm(route_h),
                        'limit': _format_hours_hhmm(limit_h),
                        'plate': plate,
                    }
                )

    def _validate_vehicle_and_documents(self):
        super()._validate_vehicle_and_documents()
        self._validate_second_driver_requirement()

    def action_activate(self):
        self._validate_second_driver_requirement()
        res = super().action_activate()
        # Solo publica la nota informativa si el contrato supera el límite de horas y tiene alertas
        for rec in self:
            if rec.requires_second_driver and rec.rest_alert_state == 'warning':
                company = rec.company_id or self.env.company
                min_rest = company.fuec_min_driver_rest_hours or 8.0
                rec.message_post(
                    body=Markup(
                        '<p>⚠️ <strong>Alerta informativa de Jornadas y Descansos:</strong> '
                        'Revisa la pestaña <b>Jornadas y Descansos</b> (descanso mínimo configurado: <b>%s</b>).</p>'
                    ) % escape(_format_hours_hhmm(min_rest)),
                    subtype_xmlid='mail.mt_note',
                )
        return res

    # -------------------------------------------------------------------------
    # 3. ALERTAS DE DESCANSOS (SOLO CUANDO EL CONTRATO SUPERA EL LÍMITE DE HORAS)
    # -------------------------------------------------------------------------
    @api.depends(
        'estimated_route_hours',
        'requires_second_driver',
        'driver_1_id',
        'driver_2_id',
        'driver_rest_ids.driver_role',
        'driver_rest_ids.driver_id',
        'driver_rest_ids.driving_hours',
        'driver_rest_ids.rest_hours',
        'company_id.fuec_max_single_driver_hours',
        'company_id.fuec_min_driver_rest_hours',
    )
    def _compute_rest_alerts(self):
        for rec in self:
            # Si el contrato NO supera las horas configuradas, no se genera ninguna alerta
            if not rec.requires_second_driver:
                rec.rest_alert_state = 'none'
                rec.rest_alert_html = False
                continue

            company = rec.company_id or self.env.company
            max_drive = company.fuec_max_single_driver_hours or 8.0
            min_rest = company.fuec_min_driver_rest_hours or 8.0
            warnings = []

            if not rec.driver_rest_ids:
                warnings.append(
                    _('Este contrato supera %(limit)s (duración: %(route)s) y aún no tiene turnos/descansos '
                      'registrados en la pestaña "Jornadas y Descansos".') % {
                        'limit': _format_hours_hhmm(max_drive),
                        'route': _format_hours_hhmm(rec.estimated_route_hours),
                    }
                )

            for line in rec.driver_rest_ids:
                driver_name = line.driver_id.name if line.driver_id else dict(
                    line._fields['driver_role'].selection
                ).get(line.driver_role, '')
                if line.driving_hours > max_drive:
                    warnings.append(
                        _('%(driver)s: jornada continua de %(actual)s supera el límite configurado (%(limit)s).') % {
                            'driver': driver_name,
                            'actual': _format_hours_hhmm(line.driving_hours),
                            'limit': _format_hours_hhmm(max_drive),
                        }
                    )
                if line.rest_hours <= 0.0:
                    warnings.append(
                        _('%(driver)s: sin descanso registrado (mínimo recomendado: %(min)s).') % {
                            'driver': driver_name,
                            'min': _format_hours_hhmm(min_rest),
                        }
                    )
                elif line.rest_hours < min_rest:
                    warnings.append(
                        _('%(driver)s: descanso de %(actual)s es inferior al mínimo configurado (%(min)s).') % {
                            'driver': driver_name,
                            'actual': _format_hours_hhmm(line.rest_hours),
                            'min': _format_hours_hhmm(min_rest),
                        }
                    )

            if warnings:
                items = Markup('').join(Markup('<li>%s</li>') % escape(w) for w in warnings)
                rec.rest_alert_state = 'warning'
                rec.rest_alert_html = Markup(
                    '<div class="alert alert-warning mb-3" role="alert">'
                    '<strong>⚠️ ALERTA DE JORNADAS Y DESCANSOS (Solo informativo · Mínimo descanso: %(min)s):</strong>'
                    '<ul class="mb-0 mt-1 ps-3">%(items)s</ul>'
                    '</div>'
                ) % {
                    'min': escape(_format_hours_hhmm(min_rest)),
                    'items': items,
                }
            else:
                rec.rest_alert_state = 'ok'
                rec.rest_alert_html = Markup(
                    '<div class="alert alert-success mb-2" role="alert">'
                    '<strong>✅ DESCANSOS EN REGLA:</strong> Todos los registros cumplen el mínimo configurado '
                    '(%(min)s) y el límite continuo (%(max)s).'
                    '</div>'
                ) % {
                    'min': escape(_format_hours_hhmm(min_rest)),
                    'max': escape(_format_hours_hhmm(max_drive)),
                }
