# -*- coding: utf-8 -*-
import base64
from datetime import date

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class Fuec(models.Model):
    """Modelo principal para la gestión y emisión de FUEC con soporte de Portal y Token."""
    _name = 'fuec.fuec'
    _description = 'FUEC - Formato Único de Extracto del Contrato'
    _inherit = ['portal.mixin', 'mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    # Días de anticipación para alertar por vencimiento de licencia del Conductor 1
    LICENSE_ALERT_DAYS = 20
    # Cantidad de dígitos con ceros a la izquierda para el Número de Servicio (4 -> '0005', 2 -> '05')
    SERVICE_NUMBER_PADDING = 4

    # -------------------------------------------------------------------------
    # VALORES POR DEFECTO
    # -------------------------------------------------------------------------
    def _default_resolution_number(self):
        """Lee la Resolución FUEC desde Parámetros del Sistema (compatible con Odoo 19 y 20)."""
        param = self.env['ir.config_parameter'].sudo().search(
            [('key', '=', 'fuec.resolution_number')],
            limit=1,
        )
        return param.value or ''

    # -------------------------------------------------------------------------
    # IDENTIFICACIÓN, EMPRESA Y ESTADO
    # -------------------------------------------------------------------------
    name = fields.Char(
        string='Consecutivo FUEC',
        required=True,
        copy=False,
        readonly=True,
        default='Nuevo',
        tracking=True,
    )
    company_id = fields.Many2one(
        comodel_name='res.company',
        string='Empresa',
        required=True,
        default=lambda self: self.env.company,
        tracking=True,
    )
    active = fields.Boolean(string='Activo', default=True)
    state = fields.Selection(
        selection=[
            ('draft', 'Borrador'),
            ('active', 'Activo'),
            ('expired', 'Vencido'),
            ('cancelled', 'Anulado'),
        ],
        string='Estado',
        default='draft',
        required=True,
        tracking=True,
    )
    generated_fuec_number = fields.Char(
        string='Número FUEC Generado',
        compute='_compute_generated_fuec_number',
        store=True,
        readonly=True,
    )
    portal_full_url = fields.Char(
        string='Enlace de Portal',
        compute='_compute_portal_full_url',
        readonly=True,
    )

    # -------------------------------------------------------------------------
    # VEHÍCULO, EXPEDIENTE (GESTIÓN VEHÍCULOS) Y CONDUCTORES
    # -------------------------------------------------------------------------
    vehicle_id = fields.Many2one(
        comodel_name='fleet.vehicle',
        string='Vehículo',
        tracking=True,
    )
    expediente_id = fields.Many2one(
        comodel_name='gestion.vehiculo',
        string='Expediente Vehicular',
        compute='_compute_expediente_id',
        store=True,
        precompute=True,
        readonly=True,
    )
    vehicle_expediente_state = fields.Selection(
        string='Estado del Vehículo',
        related='expediente_id.state',
        readonly=True,
    )
    expiration_alerts_text = fields.Text(
        string='Alertas Documentales',
        compute='_compute_expiration_alerts',
        readonly=True,
    )
    max_document_expiration_date = fields.Date(
        string='Fecha Máx. (Documento)',
        related='expediente_id.nearest_expiration_date',
        readonly=True,
    )
    max_document_expiration_label = fields.Char(
        string='Documento Límite',
        related='expediente_id.nearest_expiration_label',
        readonly=True,
    )
    license_plate = fields.Char(
        string='Placa',
        related='vehicle_id.license_plate',
        store=True,
        readonly=True,
    )
    driver_1_id = fields.Many2one(
        comodel_name='res.partner',
        string='Conductor 1',
        compute='_compute_vehicle_drivers',
        store=True,
        precompute=True,
        readonly=False,
        tracking=True,
    )
    driver_2_id = fields.Many2one(
        comodel_name='res.partner',
        string='Conductor 2',
        compute='_compute_vehicle_drivers',
        store=True,
        precompute=True,
        readonly=False,
        tracking=True,
    )
    internal_number = fields.Char(
        string='Número Interno',
        related='expediente_id.affiliate_internal_number',
        store=True,
        readonly=True,
    )
    operation_card = fields.Char(
        string='Tarjeta de Operación',
        compute='_compute_operation_card',
        store=True,
        readonly=True,
    )
    collaboration_partner_id = fields.Many2one(
        comodel_name='res.partner',
        string='Convenio / Colaboración Empresarial',
        related='expediente_id.agreement_partner_id',
        store=True,
        readonly=True,
    )

    # -------------------------------------------------------------------------
    # AUTORIZACIÓN DE EMISIÓN CON DOCUMENTOS EN ALERTA (CON AUDITORÍA)
    # -------------------------------------------------------------------------
    approved_expired_fuec = fields.Boolean(
        string='Autorizar emisión con alerta documental',
        default=False,
        copy=False,
        tracking=True,
    )
    approved_by_id = fields.Many2one(
        comodel_name='res.users',
        string='Autorizado por',
        readonly=True,
        copy=False,
        tracking=True,
    )
    approved_date = fields.Datetime(
        string='Fecha de autorización',
        readonly=True,
        copy=False,
        tracking=True,
    )

    # -------------------------------------------------------------------------
    # FECHAS, PROYECTO Y CONTRATO (RELACIONADOS DESDE PROYECTOS)
    # -------------------------------------------------------------------------
    issue_date = fields.Date(
        string='Fecha de Expedición',
        default=fields.Date.context_today,
        tracking=True,
    )
    expiration_date = fields.Date(
        string='Fecha de Vencimiento',
        tracking=True,
    )
    contrato_id = fields.Many2one(
        comodel_name='gestion.contrato',
        string='Contrato',
        tracking=True,
    )
    contract_type_id = fields.Many2one(
        comodel_name='gestion.contrato.tipo',
        string='Tipo de Contrato',
        related='contrato_id.contract_type_id',
        store=True,
        readonly=True,
    )
    contract_number = fields.Char(
        string='Número de Contrato',
        related='contrato_id.contract_number',
        store=True,
        readonly=True,
    )
    service_number = fields.Char(
        string='Número de Servicio',
        copy=False,
        default='Nuevo',
        tracking=True,
    )
    resolution_number = fields.Char(
        string='Resolución FUEC',
        default=_default_resolution_number,
        tracking=True,
    )
    supervisor_id = fields.Many2one(
        comodel_name='res.users',
        string='Supervisor',
        default=lambda self: self.env.user,
        tracking=True,
    )
    partner_id = fields.Many2one(
        comodel_name='res.partner',
        string='Contratante / Cliente',
        tracking=True,
    )
    contract_start_date = fields.Date(
        string='Inicio de Contrato',
        related='contrato_id.date_start',
        store=True,
        readonly=True,
    )
    contract_end_date = fields.Date(
        string='Fin de Contrato',
        related='contrato_id.date_end',
        store=True,
        readonly=True,
    )
    contrato_tag_ids = fields.Many2many(
        comodel_name='gestion.contrato.tag',
        string='Etiquetas',
        related='contrato_id.tag_ids',
        readonly=True,
    )

    # -------------------------------------------------------------------------
    # RECORRIDO (DESDE PROYECTO), NOTAS Y DESGLOSE DE FECHAS PARA PDF
    # -------------------------------------------------------------------------
    origin_destination = fields.Text(
        string='Origen - Recorrido - Destino',
        related='contrato_id.origin_destination',
        store=True,
        readonly=True,
    )
    notes = fields.Text(string='Notas Adicionales')

    exp_day = fields.Char(
        string='Día Expedición',
        compute='_compute_date_parts',
        store=True,
    )
    exp_month = fields.Char(
        string='Mes Expedición',
        compute='_compute_date_parts',
        store=True,
    )
    exp_year = fields.Char(
        string='Año Expedición',
        compute='_compute_date_parts',
        store=True,
    )
    ven_day = fields.Char(
        string='Día Vencimiento',
        compute='_compute_date_parts',
        store=True,
    )
    ven_month = fields.Char(
        string='Mes Vencimiento',
        compute='_compute_date_parts',
        store=True,
    )
    ven_year = fields.Char(
        string='Año Vencimiento',
        compute='_compute_date_parts',
        store=True,
    )

    # -------------------------------------------------------------------------
    # SECUENCIA DE NÚMERO DE SERVICIO POR PROYECTO
    # -------------------------------------------------------------------------
    def _get_next_service_int(self, contrato):
        """Calcula el siguiente número entero disponible para el proyecto (sin reutilizar números)."""
        if not contrato:
            return 0
        existing_fuecs = self.with_context(active_test=False).sudo().search([
            ('contrato_id', '=', contrato.id),
        ])
        max_existing = 0
        for fuec in existing_fuecs:
            raw_number = (fuec.service_number or '').strip()
            if raw_number.isdigit():
                max_existing = max(max_existing, int(raw_number))
        contrato_counter = contrato.sudo().fuec_last_service_number or 0
        return max(max_existing, contrato_counter) + 1

    def _format_service_number(self, number_int):
        """Formatea el consecutivo entero con ceros a la izquierda (ej. 5 -> '0005')."""
        return str(number_int).zfill(self.SERVICE_NUMBER_PADDING)

    def _consume_next_service_number(self, contrato):
        """Asigna el siguiente consecutivo del contrato y actualiza el contador guardado en Proyectos."""
        if not contrato:
            return 'Nuevo'
        next_int = self._get_next_service_int(contrato)
        contrato.sudo().write({'fuec_last_service_number': next_int})
        return self._format_service_number(next_int)

    # -------------------------------------------------------------------------
    # PORTAL MIXIN (RUTA, NOMBRE DEL ARCHIVO PDF Y URL COMPLETA CON TOKEN)
    # -------------------------------------------------------------------------
    def _compute_access_url(self):
        """Define la ruta base del portal para cada FUEC."""
        super()._compute_access_url()
        for rec in self:
            rec.access_url = f'/my/fuec/{rec.id}'

    @api.depends('access_token')
    def _compute_portal_full_url(self):
        """Expone el enlace completo del portal con token para el widget OWL 3 de compartir."""
        param = self.env['ir.config_parameter'].sudo().search(
            [('key', '=', 'web.base.url')],
            limit=1,
        )
        base_url = (param.value or '').rstrip('/')
        for rec in self:
            if isinstance(rec.id, int) and rec.access_token:
                rec.portal_full_url = f'{base_url}/my/fuec/{rec.id}?access_token={rec.access_token}'
            else:
                rec.portal_full_url = False

    def _get_report_base_filename(self):
        """Obligatorio para CustomerPortal._show_report(): define el nombre base del PDF descargado."""
        self.ensure_one()
        return f'FUEC {self.generated_fuec_number or self.name}'

    def _get_portal_full_url(self):
        """Construye la URL absoluta completa (dominio + ruta + access_token) para el código QR."""
        self.ensure_one()
        param = self.env['ir.config_parameter'].sudo().search(
            [('key', '=', 'web.base.url')],
            limit=1,
        )
        base_url = (param.value or '').rstrip('/')
        portal_path = self.get_portal_url()
        return f'{base_url}{portal_path}'

    # -------------------------------------------------------------------------
    # MÉTODOS CALCULADOS Y ONCHANGE
    # -------------------------------------------------------------------------
    @api.depends('vehicle_id')
    def _compute_expediente_id(self):
        """Enlaza automáticamente el FUEC con el Expediente en Gestión Vehículos."""
        Expediente = self.env['gestion.vehiculo']
        for rec in self:
            if rec.vehicle_id:
                rec.expediente_id = Expediente.search(
                    [('vehicle_id', '=', rec.vehicle_id.id)],
                    limit=1,
                )
            else:
                rec.expediente_id = False

    @api.depends(
        'expediente_id',
        'expediente_id.documento_ids',
        'expediente_id.documento_ids.active',
        'expediente_id.documento_ids.doc_type_id',
        'expediente_id.documento_ids.doc_type_id.code',
        'expediente_id.documento_ids.doc_type_id.name',
        'expediente_id.documento_ids.document_number',
        'expediente_id.documento_ids.expiration_date',
    )
    def _compute_operation_card(self):
        """Obtiene automáticamente el N° Póliza/Certificado del documento Tarjeta de Operación (TOP)."""
        def _is_top_document(doc):
            code = (doc.doc_type_id.code or '').strip().upper()
            name = (doc.doc_type_id.name or '').strip().lower()
            return (
                code in ('TOP', 'TO')
                or 'tarjeta de operaci' in name
                or name == 'top'
            )

        for rec in self:
            if not rec.expediente_id:
                rec.operation_card = False
                continue

            top_docs = rec.expediente_id.documento_ids.filtered(
                lambda d: d.active and d.document_number and _is_top_document(d)
            )
            if top_docs:
                latest_top = top_docs.sorted(
                    key=lambda d: (d.expiration_date or date.min, d.id),
                    reverse=True,
                )[0]
                rec.operation_card = latest_top.document_number
            else:
                rec.operation_card = False

    def _collect_all_alerts(self, expediente):
        """Reúne en una sola lista las alertas de documentos del vehículo y la licencia del Conductor 1."""
        self.ensure_one()
        if not expediente:
            return []

        alerts = list(expediente.get_expiration_alerts(only_fuec_required=True))

        # Verificación adicional de la Licencia de Conducción del Conductor 1
        lic_exp = expediente.driver_1_license_expiration
        if lic_exp:
            today = fields.Date.context_today(self)
            delta_days = (lic_exp - today).days
            driver_name = expediente.driver_1_id.name or _('Conductor 1')
            if delta_days < 0:
                alerts.append(
                    _('VENCIDO: Licencia de conducción de %(driver)s venció el %(date)s.',
                      driver=driver_name,
                      date=lic_exp.strftime('%d/%m/%Y'))
                )
            elif 0 <= delta_days <= self.LICENSE_ALERT_DAYS:
                alerts.append(
                    _('PRÓXIMO A VENCER: Licencia de conducción de %(driver)s vence en %(days)s días (%(date)s).',
                      driver=driver_name,
                      days=delta_days,
                      date=lic_exp.strftime('%d/%m/%Y'))
                )
        return alerts

    @api.depends(
        'vehicle_id',
        'expediente_id',
        'expediente_id.state',
        'expediente_id.driver_1_id',
        'expediente_id.driver_1_license_expiration',
        'expediente_id.documento_ids.expiration_date',
        'expediente_id.documento_ids.status',
    )
    def _compute_expiration_alerts(self):
        """Consulta en tiempo real alertas de documentos y licencia C1 para mostrarlas en pantalla."""
        for rec in self:
            if not rec.expediente_id:
                rec.expiration_alerts_text = False
                continue
            alerts = rec._collect_all_alerts(rec.expediente_id)
            rec.expiration_alerts_text = '\n'.join(alerts) if alerts else False

    @api.depends('vehicle_id', 'vehicle_id.driver_id', 'vehicle_id.future_driver_id')
    def _compute_vehicle_drivers(self):
        """Asigna y almacena Conductor 1 y Conductor 2 desde el vehículo seleccionado."""
        for rec in self:
            if rec.vehicle_id:
                rec.driver_1_id = rec.vehicle_id.driver_id
                rec.driver_2_id = rec.vehicle_id.future_driver_id
            else:
                rec.driver_1_id = False
                rec.driver_2_id = False

    @api.depends('resolution_number', 'issue_date', 'contract_number', 'service_number')
    def _compute_generated_fuec_number(self):
        """Genera el código completo FUEC: Resolución + Año + Contrato + Servicio."""
        for rec in self:
            year = rec.issue_date.year if rec.issue_date else fields.Date.context_today(rec).year
            service = '' if rec.service_number == 'Nuevo' else (rec.service_number or '')
            rec.generated_fuec_number = (
                f"{rec.resolution_number or ''}"
                f"{year}"
                f"{rec.contract_number or ''}"
                f"{service}"
            )

    @api.depends('issue_date', 'expiration_date')
    def _compute_date_parts(self):
        """Desglosa día, mes y año de expedición y vencimiento para el reporte PDF."""
        for rec in self:
            if rec.issue_date:
                rec.exp_day = rec.issue_date.strftime('%d')
                rec.exp_month = rec.issue_date.strftime('%m')
                rec.exp_year = rec.issue_date.strftime('%Y')
            else:
                rec.exp_day = False
                rec.exp_month = False
                rec.exp_year = False

            if rec.expiration_date:
                rec.ven_day = rec.expiration_date.strftime('%d')
                rec.ven_month = rec.expiration_date.strftime('%m')
                rec.ven_year = rec.expiration_date.strftime('%Y')
            else:
                rec.ven_day = False
                rec.ven_month = False
                rec.ven_year = False

    def _get_suggested_expiration_date(self, expediente, contract_end_date=False):
        """Devuelve la fecha sugerida basada en Próximo Vencimiento (respetando Fin de Contrato si vence antes)."""
        if not expediente or not expediente.nearest_expiration_date:
            return False
        suggested = expediente.nearest_expiration_date
        if contract_end_date and contract_end_date < suggested:
            suggested = contract_end_date
        return suggested

    @api.onchange('vehicle_id')
    def _onchange_vehicle_id(self):
        """Autocompleta proyecto y asigna la Fecha de Vencimiento según el Próximo Vencimiento del vehículo."""
        if not self.vehicle_id:
            return
        expediente = self.env['gestion.vehiculo'].search(
            [('vehicle_id', '=', self.vehicle_id.id)],
            limit=1,
        )
        if not expediente:
            return
        if expediente.contrato_id and not self.contrato_id:
            self.contrato_id = expediente.contrato_id
            self._onchange_contrato_id()

        contract_end = self.contrato_id.date_end if self.contrato_id else False
        suggested_date = self._get_suggested_expiration_date(expediente, contract_end_date=contract_end)
        if suggested_date:
            self.expiration_date = suggested_date

    @api.onchange('contrato_id')
    def _onchange_contrato_id(self):
        """Autocompleta cliente, supervisor, consecutivo por proyecto y ajusta la fecha si el contrato vence antes."""
        if self.contrato_id:
            if self.contrato_id.partner_id:
                self.partner_id = self.contrato_id.partner_id
            if self.contrato_id.supervisor_id:
                self.supervisor_id = self.contrato_id.supervisor_id

            origin_contrato_id = self._origin.contrato_id.id if self._origin else False
            if not self._origin.id or self.contrato_id.id != origin_contrato_id:
                next_int = self._get_next_service_int(self.contrato_id)
                self.service_number = self._format_service_number(next_int)
            elif self._origin.service_number:
                self.service_number = self._origin.service_number

            # Si el nuevo proyecto termina antes de la fecha actual del FUEC, la ajusta al fin de contrato
            if self.contrato_id.date_end and self.expiration_date and self.expiration_date > self.contrato_id.date_end:
                self.expiration_date = self.contrato_id.date_end
        else:
            if not self._origin.id or self.state == 'draft':
                self.service_number = 'Nuevo'

    # -------------------------------------------------------------------------
    # VALIDACIONES DE FECHAS, UNICIDAD, VEHÍCULO, DOCUMENTOS Y LICENCIA
    # -------------------------------------------------------------------------
    @api.constrains('contrato_id', 'service_number')
    def _check_unique_service_number_per_project(self):
        """Garantiza que no se repita el mismo Número de Servicio dentro de un mismo Proyecto."""
        for rec in self:
            if not rec.contrato_id or not rec.service_number or rec.service_number == 'Nuevo':
                continue
            duplicate = self.with_context(active_test=False).sudo().search([
                ('contrato_id', '=', rec.contrato_id.id),
                ('service_number', '=', rec.service_number),
                ('id', '!=', rec.id),
            ], limit=1)
            if duplicate:
                raise ValidationError(
                    _('El Número de Servicio "%(num)s" ya fue asignado en el contrato "%(contrato)s" '
                      '(FUEC %(fuec)s).')
                    % {
                        'num': rec.service_number,
                        'project': rec.contrato_id.name,
                        'fuec': duplicate.name,
                    }
                )

    @api.constrains('issue_date', 'expiration_date', 'contract_end_date', 'vehicle_id', 'state', 'approved_expired_fuec')
    def _check_fuec_dates(self):
        """Valida orden lógico de fechas, tope por documento del vehículo y fin de contrato."""
        Expediente = self.env['gestion.vehiculo']
        for rec in self:
            if rec.state in ('expired', 'cancelled'):
                continue

            if rec.issue_date and rec.expiration_date and rec.expiration_date < rec.issue_date:
                raise ValidationError(
                    _('La Fecha de Vencimiento (%s) no puede ser anterior a la Fecha de Expedición (%s).')
                    % (rec.expiration_date.strftime('%d/%m/%Y'), rec.issue_date.strftime('%d/%m/%Y'))
                )

            # Bloqueo estricto contra el Próximo Vencimiento en Gestión Vehículos
            expediente = rec.expediente_id or (
                Expediente.search([('vehicle_id', '=', rec.vehicle_id.id)], limit=1)
                if rec.vehicle_id else False
            )
            if expediente and rec.expiration_date and expediente.nearest_expiration_date:
                max_doc_date = expediente.nearest_expiration_date
                is_past_before_issue = bool(rec.issue_date and max_doc_date < rec.issue_date)
                if rec.expiration_date > max_doc_date and not (is_past_before_issue and rec.approved_expired_fuec):
                    doc_name = expediente.nearest_expiration_label or _('documento del vehículo')
                    raise ValidationError(
                        _('BLOQUEADO: La Fecha de Vencimiento seleccionada (%(fuec_end)s) no está permitida.\n\n'
                          'La fecha máxima para este vehículo es el %(max_date)s debido al vencimiento '
                          'del documento "%(doc)s" en Gestión Vehículos.')
                        % {
                            'fuec_end': rec.expiration_date.strftime('%d/%m/%Y'),
                            'max_date': max_doc_date.strftime('%d/%m/%Y'),
                            'doc': doc_name,
                        }
                    )

            if rec.expiration_date and rec.contract_end_date and rec.expiration_date > rec.contract_end_date:
                raise ValidationError(
                    _('BLOQUEADO: La Fecha de Vencimiento del FUEC (%(fuec_end)s) no puede superar '
                      'la Fecha Fin de Contrato del contrato "%(contrato)s" (%(contract_end)s).')
                    % {
                        'fuec_end': rec.expiration_date.strftime('%d/%m/%Y'),
                        'project': rec.contrato_id.name or _('Sin contrato'),
                        'contract_end': rec.contract_end_date.strftime('%d/%m/%Y'),
                    }
                )

    def _validate_vehicle_and_documents(self):
        """Bloquea la emisión si el vehículo está Inactivo o tiene alertas en documentos/licencia C1."""
        Expediente = self.env['gestion.vehiculo']
        for rec in self:
            if not rec.vehicle_id or rec.state in ('expired', 'cancelled'):
                continue

            expediente = rec.expediente_id or Expediente.search(
                [('vehicle_id', '=', rec.vehicle_id.id)],
                limit=1,
            )
            if not expediente:
                raise ValidationError(
                    _('El vehículo "%s" no tiene un Expediente Vehicular en Gestión Vehículos. '
                      'Ábrelo en Flota y haz clic en "Expediente" para crearlo.')
                    % rec.vehicle_id.display_name
                )

            if expediente.state == 'inactivo' or not expediente.is_active_vehicle:
                raise ValidationError(
                    _('BLOQUEADO: El vehículo "%s" se encuentra INACTIVO en Gestión Vehículos. '
                      'Activa el vehículo en su expediente antes de emitir o guardar un FUEC.')
                    % (expediente.license_plate or rec.vehicle_id.display_name)
                )

            if not rec.approved_expired_fuec:
                alerts = rec._collect_all_alerts(expediente)
                if alerts:
                    detail = '\n- '.join(alerts)
                    raise ValidationError(
                        _('BLOQUEADO: El vehículo "%(plate)s" tiene documentos o licencias con alerta en Gestión Vehículos:\n'
                          '- %(detail)s\n\n'
                          'Actualiza las vigencias en su Expediente o activa el interruptor "Autorizar emisión" debajo del consecutivo si tienes permiso.')
                        % {
                            'plate': expediente.license_plate or rec.vehicle_id.display_name,
                            'detail': detail,
                        }
                    )

    @api.constrains('vehicle_id', 'state', 'approved_expired_fuec')
    def _check_vehicle_and_documents(self):
        """Ejecuta el bloqueo automáticamente al crear o modificar un FUEC."""
        self._validate_vehicle_and_documents()

    # -------------------------------------------------------------------------
    # ACCIÓN PLANIFICADA DIARIA (CRON): VENCIMIENTO AUTOMÁTICO DE FUEC
    # -------------------------------------------------------------------------
    @api.model
    def _cron_expire_fuecs(self):
        """Pasa automáticamente a estado Vencido los FUEC activos cuya fecha de vencimiento ya pasó."""
        today = fields.Date.context_today(self)
        expired_fuecs = self.search([
            ('state', '=', 'active'),
            ('expiration_date', '!=', False),
            ('expiration_date', '<', today),
        ])
        if expired_fuecs:
            expired_fuecs.write({'state': 'expired'})
            for rec in expired_fuecs:
                rec.message_post(
                    body=_('Vencimiento automático: el FUEC pasó a estado Vencido al superar su fecha límite (%s).')
                    % rec.expiration_date.strftime('%d/%m/%Y')
                )

    # -------------------------------------------------------------------------
    # CREACIÓN Y ESCRITURA (SECUENCIA POR PROYECTO, FECHA AUTOMÁTICA Y TOKEN)
    # -------------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        """Asigna consecutivo, servicio por proyecto, fecha de vencimiento sugerida, auditoría y token."""
        seq_model = self.env['ir.sequence']
        Contrato = self.env['gestion.contrato']
        Expediente = self.env['gestion.vehiculo']
        now = fields.Datetime.now()

        for vals in vals_list:
            if not vals.get('name') or vals.get('name') == 'Nuevo':
                vals['name'] = seq_model.next_by_code('fuec.fuec') or 'Nuevo'

            contrato = Contrato.browse(vals['contrato_id']) if vals.get('contrato_id') else False
            if contrato:
                vals['service_number'] = self._consume_next_service_number(contrato)
            else:
                vals['service_number'] = 'Nuevo'

            # Si no enviaron fecha de vencimiento manualmente, toma el Próximo Vencimiento del vehículo
            if not vals.get('expiration_date') and vals.get('vehicle_id'):
                expediente = Expediente.search([('vehicle_id', '=', vals['vehicle_id'])], limit=1)
                contract_end = contrato.date_end if project else False
                suggested = self._get_suggested_expiration_date(expediente, contract_end_date=contract_end)
                if suggested:
                    vals['expiration_date'] = suggested

            if vals.get('approved_expired_fuec'):
                vals['approved_by_id'] = self.env.user.id
                vals['approved_date'] = now
            else:
                vals['approved_by_id'] = False
                vals['approved_date'] = False

        records = super().create(vals_list)
        for rec in records:
            rec._portal_ensure_token()
        return records

    def write(self, vals):
        """Registra auditoría de aprobación y reasigna Número de Servicio si cambia el Proyecto en borrador."""
        vals_to_write = dict(vals)
        if 'approved_expired_fuec' in vals_to_write:
            if vals_to_write['approved_expired_fuec']:
                vals_to_write['approved_by_id'] = self.env.user.id
                vals_to_write['approved_date'] = fields.Datetime.now()
            else:
                vals_to_write['approved_by_id'] = False
                vals_to_write['approved_date'] = False

        if 'contrato_id' in vals_to_write:
            new_contrato_id = vals_to_write.get('contrato_id')
            new_contrato = self.env['gestion.contrato'].browse(new_contrato_id) if new_contrato_id else False
            for rec in self:
                rec_vals = dict(vals_to_write)
                if rec.state == 'draft' and rec.contrato_id.id != (new_contrato_id or False):
                    if new_contrato:
                        rec_vals['service_number'] = rec._consume_next_service_number(new_contrato)
                    else:
                        rec_vals['service_number'] = 'Nuevo'
                super(Fuec, rec).write(rec_vals)
            return True

        return super().write(vals_to_write)

    # -------------------------------------------------------------------------
    # GENERACIÓN DE CÓDIGO QR CON ENLACE Y TOKEN DEL PORTAL
    # -------------------------------------------------------------------------
    def _get_fuec_qr_data_uri(self):
        """Genera el código QR en base64 apuntando directamente al enlace del portal con token."""
        self.ensure_one()
        qr_url = self._get_portal_full_url()
        try:
            qr_bytes = self.env['ir.actions.report'].sudo().barcode(
                'QR', qr_url, width=160, height=160, humanreadable=0
            )
            return 'data:image/png;base64,' + base64.b64encode(qr_bytes).decode('ascii')
        except Exception:
            return False

    # -------------------------------------------------------------------------
    # ACCIONES DE BOTONES, IMPRESIÓN PDF Y VISTA PREVIA DEL PORTAL
    # -------------------------------------------------------------------------
    def action_activate(self):
        """Valida fechas, estado y vigencias del vehículo antes de pasar el FUEC a estado Activo."""
        self._check_fuec_dates()
        self._validate_vehicle_and_documents()
        self.write({'state': 'active'})

    def action_expire(self):
        """Marca el FUEC como Vencido."""
        self.write({'state': 'expired'})

    def action_cancel(self):
        """Anula el registro FUEC."""
        self.write({'state': 'cancelled'})

    def action_draft(self):
        """Regresa el FUEC a estado Borrador para permitir editarlo."""
        self.write({'state': 'draft'})

    def action_print_fuec(self):
        """Dispara la descarga del reporte PDF oficial del FUEC."""
        return self.env.ref('fuec.action_report_fuec').report_action(self)

    def action_preview_fuec(self):
        """Abre la vista del portal con token en el navegador (igual que Previsualizar en Ventas)."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'target': 'new',
            'url': self.get_portal_url(),
        }

    def action_open_expediente(self):
        """Abre directamente el Expediente Vehicular asociado en Gestión Vehículos."""
        self.ensure_one()
        if not self.expediente_id:
            return False
        return {
            'type': 'ir.actions.act_window',
            'name': _('Expediente Vehicular'),
            'res_model': 'gestion.vehiculo',
            'res_id': self.expediente_id.id,
            'view_mode': 'form',
            'target': 'current',
        }
