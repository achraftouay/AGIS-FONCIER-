import csv,json,math,re,unicodedata
from urllib.parse import urlencode
from qgis.PyQt.QtCore import QUrl, QSettings, QVariant
from qgis.PyQt.QtNetwork import QNetworkRequest
from qgis.PyQt.QtWidgets import (QAction,QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QLineEdit,QPushButton,QTabWidget,QWidget,QComboBox,QSpinBox,QTableWidget,QTableWidgetItem,QFileDialog,QMessageBox,QCheckBox,QHeaderView,QProgressDialog,QApplication,QDialogButtonBox,QScrollArea,QGridLayout)
from qgis.core import QgsBlockingNetworkRequest,QgsGeometry,QgsPointXY,QgsProject,QgsCoordinateReferenceSystem,QgsCoordinateTransform,QgsVectorLayer,QgsFeature,QgsField,QgsVectorFileWriter
GEO='https://data.geopf.fr/geocodage';CAD='https://apicarto.ign.fr/api/cadastre/parcelle';ENT='https://recherche-entreprises.api.gouv.fr/search'
ADMIN='https://api-lannuaire.service-public.fr/api/explore/v2.1/catalog/datasets/api-lannuaire-administration/records'
DATASET='https://www.data.gouv.fr/api/1/datasets/registre-national-dimmatriculation-des-coproprietes/'
MODES=[('Adresse vers parcelles',['adresse','insee']),('Parcelle vers adresse',['insee','prefixe','section','numero']),('Coordonnees',['x','y','epsg']),('SIRET / entreprise',['siret'])]
COLS=['recherche','statut','adresse','code_postal','commune','code_insee','parcelle','distance_m','matricule_rnic','nom_copropriete','type_syndic','nom_entreprise','siren','siret','adresse_syndic','email','telephone','mandat','longitude','latitude','source','commentaire']
def norm(v):return re.sub('[^a-z0-9]','',unicodedata.normalize('NFKD',str(v or '')).encode('ascii','ignore').decode().lower())
def api(url,params=None):
    request=QNetworkRequest(QUrl(url+('?' + urlencode(params) if params else '')))
    request.setRawHeader(b'User-Agent',b'AGIS-Foncier/0.17 Achraf-TOUAY')
    client=QgsBlockingNetworkRequest()
    if client.get(request)!=QgsBlockingNetworkRequest.NoError:raise RuntimeError(client.errorMessage())
    reply=client.reply();status=reply.attribute(QNetworkRequest.HttpStatusCodeAttribute)
    if status and int(status)>=400:raise RuntimeError('HTTP '+str(status))
    return json.loads(bytes(reply.content()).decode('utf-8'))
def feat(url,params):return api(url,params).get('features',[])
def point(f):
    c=(f.get('geometry') or {}).get('coordinates',[])
    return (float(c[0]),float(c[1])) if len(c)>1 and isinstance(c[0],(float,int)) else None
def props(f):
    p=f.get('properties') or {};c=point(f)
    return {'adresse':p.get('label',''),'code_postal':p.get('postcode',''),'commune':p.get('city',p.get('name','')),'code_insee':p.get('citycode',''),'longitude':c[0] if c else '', 'latitude':c[1] if c else ''}
def geo(q):
    f=feat(GEO+'/search',{'q':q,'index':'address','limit':1})
    return props(f[0]) if f else {}
def reverse(p,index='address'):
    f=feat(GEO+'/reverse',{'lon':p[0],'lat':p[1],'index':index,'limit':1})
    return props(f[0]) if f else {}
def sec(v):
    s=str(v).strip().upper()
    if not re.fullmatch('[A-Z]{1,2}|[0-9]{1,2}',s):raise ValueError('Section invalide')
    return s.zfill(2) if s.isdigit() else s
def geometry(obj):
    from osgeo import ogr
    g=ogr.CreateGeometryFromJson(json.dumps(obj))
    return QgsGeometry.fromWkt(g.ExportToWkt()) if g else QgsGeometry()
def parcels(insee,prefix,section,num):
    fs=feat(CAD,{'code_insee':insee,'section':sec(section).zfill(2),'numero':str(int(num)).zfill(4),'source_ign':'PCI'})
    return [f for f in fs if str((f.get('properties') or {}).get('com_abs','000')).zfill(3)==str(prefix or '000').zfill(3)]
def ref(f):
    p=f.get('properties') or {}
    try:return str(p.get('com_abs','000')).zfill(3)+' '+str(p.get('section',''))+' '+str(p.get('numero','')).zfill(4)
    except Exception:return str(p.get('idu',''))
def distance(a,b):
    lon1,lat1,lon2,lat2=map(math.radians,[a[0],a[1],b[0],b[1]])
    return round(12742000*math.asin(min(1,math.sqrt(math.sin((lat2-lat1)/2)**2+math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2))))
def value(row,*aliases):
    normalized={norm(k):v for k,v in row.items()}
    for a in aliases:
        v=normalized.get(norm(a))
        if v is not None and str(v).strip():return str(v).strip()
    return ''
class SettingsDialog(QDialog):
    def __init__(self,parent,mode,columns,selected):
        super().__init__(parent)
        self.setWindowTitle('AGIS | Parametrage des colonnes')
        self.resize(560,510)
        layout=QVBoxLayout(self)
        layout.addWidget(QLabel('Choisir les champs visibles et exportes pour : '+MODES[mode][0]))
        scroll=QScrollArea();scroll.setWidgetResizable(True)
        panel=QWidget();grid=QGridLayout(panel);self.boxes={}
        for i,key in enumerate(columns):
            cb=QCheckBox(key.replace('_',' ').capitalize());cb.setChecked(key in selected)
            grid.addWidget(cb,i//2,i%2);self.boxes[key]=cb
        scroll.setWidget(panel);layout.addWidget(scroll)
        buttons=QHBoxLayout()
        all_button=QPushButton('Tout selectionner');all_button.clicked.connect(lambda:self.set_all(True));buttons.addWidget(all_button)
        none_button=QPushButton('Tout deselectionner');none_button.clicked.connect(lambda:self.set_all(False));buttons.addWidget(none_button)
        layout.addLayout(buttons)
        actions=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        actions.accepted.connect(self.validate);actions.rejected.connect(self.reject);layout.addWidget(actions)
    def set_all(self,checked):
        for cb in self.boxes.values():cb.setChecked(checked)
    def validate(self):
        if not any(cb.isChecked() for cb in self.boxes.values()):
            QMessageBox.warning(self,'AGIS','Selectionnez au moins une colonne.');return
        self.accept()
    def selected(self):return [k for k,cb in self.boxes.items() if cb.isChecked()]

class Window(QDialog):
    def __init__(self,iface):
        super().__init__(iface.mainWindow());self.iface=iface;self.rows=[];self.file='';self.mapping={};self.headers=[];self.geometries=[]
        self.setWindowTitle('AGIS Foncier 1.0.1 | Achraf TOUAY');self.resize(1170,760)
        root=QVBoxLayout(self);h=QLabel('AGIS FONCIER  /  RECHERCHE TERRITORIALE');h.setStyleSheet('background:#000091;color:white;font-weight:bold;font-size:19px;padding:13px');root.addWidget(h)
        self.tabs=QTabWidget();root.addWidget(self.tabs,0);self.inputs={}
        for idx,(title,keys) in enumerate(MODES):
            tab=QWidget();form=QFormLayout(tab);controls={}
            for k in keys:
                if k=='epsg':
                    w=QComboBox()
                    for label,epsg in [('GPS WGS84',4326),('Lambert-93',2154),('Lambert II etendu',27572)]:w.addItem(label,str(epsg))
                else:
                    w=QLineEdit();w.setPlaceholderText(k);w.setText('000' if k=='prefixe' else '')
                controls[k]=w;form.addRow(k.upper(),w)
            self.inputs[idx]=controls
            if idx==4:
                self.rnic_labels={}
                for key,w in controls.items():
                    label=form.labelForField(w)
                    if label:self.rnic_labels[key]=label
            if idx==0:
                self.address_type=QComboBox();self.address_type.addItems(['Toutes les parcelles proches','Adresse BAN et parcelle au point']);form.addRow('Mode',self.address_type)
                self.address_radius=QSpinBox();self.address_radius.setRange(0,100);self.address_radius.setValue(15);self.address_radius.setSuffix(' m');form.addRow('Rayon',self.address_radius)
            if idx==4:
                self.origin_type=QComboBox();self.origin_type.addItems(['Adresse','Parcelle + INSEE','Coordonnees','Commune / INSEE']);form.addRow('Point de depart',self.origin_type)
                self.origin_type.currentIndexChanged.connect(self.origin_changed)
                self.rnic_radius=QSpinBox();self.rnic_radius.setRange(0,10000);self.rnic_radius.setValue(500);self.rnic_radius.setSuffix(' m');form.addRow('Rayon (0 = sans limite)',self.rnic_radius)
                form.addRow(QLabel('API RNIC uniquement. La proximite ne confirme pas le mandat du syndic.'))
            self.tabs.addTab(tab,title)
        self.tabs.currentChanged.connect(self.mode_changed)
        self.settings=QSettings('Achraf TOUAY','AGIS Foncier')
        bar=QHBoxLayout();self.batch=QCheckBox('Recherche en masse Excel / CSV');self.batch.toggled.connect(self.batch_changed);bar.addWidget(self.batch)
        b=QPushButton('Importer');b.clicked.connect(self.import_file);bar.addWidget(b)
        b=QPushButton('Modele Excel');b.clicked.connect(self.template);bar.addWidget(b)
        self.filelabel=QLabel('Mode manuel');bar.addWidget(self.filelabel,1);root.addLayout(bar)
        self.mapping_widget=QWidget();self.mapping_form=QFormLayout(self.mapping_widget);root.addWidget(self.mapping_widget)
        self.batch_epsg=QComboBox()
        for label,epsg in [('GPS',4326),('Lambert-93',2154),('Lambert II etendu',27572)]:self.batch_epsg.addItem(label,str(epsg))
        root.addWidget(self.batch_epsg)
        actions=QHBoxLayout()
        for text,fn in [('RECHERCHER',self.search),('Effacer',self.clear),('CSV',lambda:self.export(False)),('Excel',lambda:self.export(True))]:
            b=QPushButton(text);b.clicked.connect(fn);actions.addWidget(b)
        geo_button=QPushButton('QGIS / SHP / GeoPackage')
        geo_button.clicked.connect(self.export_geographic);actions.addWidget(geo_button)
        config=QPushButton('Parametres / Champs')
        config.clicked.connect(self.configure_columns);actions.addWidget(config)
        root.addLayout(actions)
        self.table=QTableWidget(0,len(COLS));self.table.setHorizontalHeaderLabels(COLS);self.table.setAlternatingRowColors(True);self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive);root.addWidget(self.table,1)
        self.status=QLabel('Pret');root.addWidget(self.status)
        self.diagnostics=QLabel('');self.diagnostics.setWordWrap(True)
        self.diagnostics.setStyleSheet('color:#a00000;background:#fff1f1;padding:5px')
        self.diagnostics.setVisible(False);root.addWidget(self.diagnostics)
        self.setStyleSheet('QDialog{background:#f6f7fb} QTabBar::tab{padding:8px;background:#e4e8f4} QTabBar::tab:selected{background:#000091;color:white} QPushButton{background:#000091;color:white;border:0;padding:9px;border-radius:4px} QLineEdit,QComboBox,QSpinBox{background:white;border:1px solid #aab;padding:4px} QTableWidget{background:white;alternate-background-color:#f0f3fa}')
        self.mode_changed(0);self.batch_changed(False)
    def origin_changed(self,idx):
        c=self.inputs[4]
        for key,w in c.items():
            active=(idx==0 and key=='adresse') or (idx==1 and key in ('insee','prefixe','section','numero')) or (idx==2 and key in ('x','y','epsg')) or (idx==3 and key in ('adresse','insee'))
            w.setVisible(active)
            label=self.rnic_labels.get(key)
            if label:label.setVisible(active)
    def mode_changed(self,idx):
        self.file='';self.filelabel.setText('Mode manuel');self.headers=[];self.build_mapping()
        self.tabs.setMaximumHeight(275 if idx==4 else 245)
        self.batch_epsg.setVisible(idx==2 and self.batch.isChecked())
        if idx==4:self.origin_changed(self.origin_type.currentIndex())
        defaults={0:['recherche','statut','adresse','parcelle'],1:['recherche','statut','adresse','commune','code_postal'],2:['recherche','statut','adresse','parcelle','commune'],3:['recherche','statut','nom_entreprise','siret','adresse_syndic'],4:['statut','distance_m','adresse','nom_copropriete','nom_entreprise','siret','matricule_rnic'],5:['statut','nom_entreprise','siren','siret','adresse_syndic','email','telephone']}[idx]
        saved=self.settings.value('columns/'+str(idx),'')
        shown=[k for k in str(saved).split('|') if k in COLS] if saved else defaults
        self.apply_columns(shown)
        self.table.setColumnWidth(COLS.index('adresse'),340)
        # Always display technical errors rather than hiding them in an invisible column.
        self.table.setColumnHidden(COLS.index('commentaire'),False)
        self.table.setColumnWidth(COLS.index('commentaire'),420)
    def selected_columns(self):
        return [k for k in COLS if not self.table.isColumnHidden(COLS.index(k))]
    def apply_columns(self,columns):
        for i,k in enumerate(COLS):self.table.setColumnHidden(i,k not in columns)
        for k,width in [('adresse',340),('commentaire',410),('nom_entreprise',230),('adresse_syndic',300)]:
            if k in columns:self.table.setColumnWidth(COLS.index(k),width)
    def configure_columns(self):
        idx=self.tabs.currentIndex()
        dialog=SettingsDialog(self,idx,COLS,self.selected_columns())
        if dialog.exec_()==QDialog.Accepted:
            chosen=dialog.selected()
            self.settings.setValue('columns/'+str(idx),'|'.join(chosen))
            self.apply_columns(chosen)
            self.status.setText('{} champs affiches et exportes'.format(len(chosen)))
    def batch_changed(self,checked):
        self.mapping_widget.setVisible(checked);self.batch_epsg.setVisible(checked and self.tabs.currentIndex()==2)
    def build_mapping(self):
        while self.mapping_form.count():
            item=self.mapping_form.takeAt(0)
            if item.widget():item.widget().deleteLater()
        self.mapping={}
        for key in MODES[self.tabs.currentIndex()][1]:
            w=QComboBox();w.addItem('Non associe','')
            for h in self.headers:w.addItem(h,h)
            w.setCurrentIndex(next((i for i,h in enumerate(self.headers,1) if norm(h)==norm(key)),0))
            self.mapping_form.addRow(key,w);self.mapping[key]=w
    def import_file(self):
        path,_=QFileDialog.getOpenFileName(self,'Import','','Fichiers (*.xlsx *.csv)')
        if not path:return
        try:
            self.headers,_=self.records(path,True);self.file=path;self.filelabel.setText(path.split('/')[-1]);self.batch.setChecked(True);self.build_mapping()
        except Exception as ex:self.error(ex)
    def records(self,path,only_headers=False):
        if path.lower().endswith('.xlsx'):
            import openpyxl
            wb=openpyxl.load_workbook(path,read_only=True,data_only=True);it=wb.active.iter_rows(values_only=True)
            headers=[str(x or '') for x in next(it)];rows=[] if only_headers else [dict(zip(headers,['' if x is None else str(x) for x in line])) for line in it];wb.close();return headers,rows
        with open(path,encoding='utf-8-sig',errors='replace',newline='') as f:
            sample=f.read(8192);f.seek(0)
            try:dialect=csv.Sniffer().sniff(sample,delimiters=';,\t|')
            except csv.Error:dialect=csv.excel
            reader=csv.DictReader(f,dialect=dialect);return reader.fieldnames or [],([] if only_headers else list(reader))
    def template(self):
        try:
            import openpyxl
            from openpyxl.styles import Font,PatternFill
            from openpyxl.utils import get_column_letter
            path,_=QFileDialog.getSaveFileName(self,'Modele Excel','AGIS_Modele.xlsx','Excel (*.xlsx)')
            if not path:return
            wb=openpyxl.Workbook();ws=wb.active;ws.title='A remplir';keys=MODES[self.tabs.currentIndex()][1];ws.append(keys)
            for j,k in enumerate(keys,1):
                c=ws.cell(1,j);c.font=Font(color='FFFFFF',bold=True);c.fill=PatternFill('solid',fgColor='000091');ws.column_dimensions[get_column_letter(j)].width=26
                for i in range(2,102):ws.cell(i,j).number_format='@'
            ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions
            info=wb.create_sheet('Instructions');info.append(['Une ligne par recherche. Conserver INSEE et SIRET au format texte.']);info.column_dimensions['A'].width=85
            wb.save(path);self.status.setText('Modele : '+path)
        except Exception as ex:self.error(ex)
    def clear(self):
        self.rows=[];self.table.setRowCount(0);self.status.setText('Resultats effaces')
        self.diagnostics.setText('');self.diagnostics.setVisible(False)
    def add(self,row):
        self.rows.append(row);i=self.table.rowCount();self.table.insertRow(i)
        for j,k in enumerate(COLS):self.table.setItem(i,j,QTableWidgetItem(str(row.get(k,'') if row.get(k,'') is not None else '')))
    def error(self,ex):
        msg=type(ex).__name__+': '+str(ex)
        self.status.setText('Erreur : '+msg)
        self.diagnostics.setText(msg);self.diagnostics.setVisible(True)
        QMessageBox.warning(self,'AGIS',msg)
    def coordinates(self,data):
        epsg=str(data.get('epsg') or '4326').split()[0]
        pt=QgsCoordinateTransform(QgsCoordinateReferenceSystem('EPSG:'+epsg),QgsCoordinateReferenceSystem('EPSG:4326'),QgsProject.instance()).transform(QgsPointXY(float(str(data['x']).replace(',','.')),float(str(data['y']).replace(',','.'))))
        return pt.x(),pt.y()
    def startpoint(self,data,mode):
        if mode==0:
            a=geo(data.get('adresse',''))
            return (a.get('longitude'),a.get('latitude')) if a else None
        if mode==1:
            fs=parcels(data['insee'],data.get('prefixe','000'),data['section'],data['numero'])
            if not fs:return None
            g=geometry(fs[0]['geometry']);p=g.pointOnSurface().asPoint();return (p.x(),p.y())
        if mode==2:return self.coordinates(data)
        loc=geo(data.get('adresse') or data.get('insee'))
        return (loc.get('longitude'),loc.get('latitude')) if loc else None
    def rnic(self,data):
        mode=self.origin_type.currentIndex() if not self.batch.isChecked() else (0 if data.get('adresse') else 1 if data.get('section') else 2 if data.get('x') else 3)
        origin=self.startpoint(data,mode)
        if not origin or None in origin:raise ValueError('Point de depart introuvable')
        insee=str(data.get('insee') or '')
        if not insee:
            # The geocoded address already carries the official commune INSEE.
            # 'municipality' is not a supported reverse index on this endpoint.
            if mode==0 and data.get('adresse'):
                insee=str(geo(data['adresse']).get('code_insee') or '')
            if not insee:
                try:
                    near=reverse(origin,'address')
                    insee=str(near.get('code_insee') or '')
                except Exception as ex:
                    raise RuntimeError('Impossible de determiner le code INSEE depuis le point : '+str(ex))
            if not insee:
                raise ValueError('Code INSEE non determine. Renseigner une adresse complete ou le code INSEE.')
        resources=api(DATASET).get('resources',[])
        daily=[r for r in resources if str(r.get('format','')).lower()=='csv' and ('quotidien' in norm(r.get('title')) or 'actualisation' in norm(r.get('title')))]
        if not daily:raise RuntimeError('RNIC quotidien indisponible')
        rid=max(daily,key=lambda r:r.get('last_modified') or '')['id'];base='https://tabular-api.data.gouv.fr/api/resources/'+rid+'/'
        headers=(api(base+'profile/').get('profile') or {}).get('header') or []
        column=next((h for h in headers if norm(h) in ('insee','codeinsee','codecommune','codeinseedelacommune')),None)
        commune_column=next((h for h in headers if norm(h) in ('commune','nomcommune','libellecommune')),None)
        postal_column=next((h for h in headers if norm(h) in ('codepostaladresse','codepostal')),None)
        search_value=insee
        if not column:
            # The current RNIC resource uses 'commune', not 'insee'.
            # Filter by the actual commune name, never apply an INSEE code to it.
            address=str(data.get('adresse') or '')
            city=''
            if mode==0 and address:
                city=str(geo(address).get('commune') or '')
            if not city and mode==3:city=str(data.get('adresse') or '')
            if not city and origin:
                try:city=str(reverse(origin,'address').get('commune') or '')
                except Exception:pass
            if commune_column and city:
                column=commune_column;search_value=city
            elif postal_column and mode==0:
                cp=str(geo(address).get('code_postal') or '')
                if cp:column=postal_column;search_value=cp
            if not column:
                raise RuntimeError('RNIC: filtre commune introuvable. Champs disponibles: '+', '.join(headers[:25]))
        params={column+'__exact':search_value,'page_size':100,'page':1};rows=[]
        for i in range(10):
            data_page=api(base+'data/',params).get('data') or []
            if not isinstance(data_page,list):raise RuntimeError('Format de reponse RNIC inattendu')
            rows.extend(data_page)
            if len(data_page)<100:break
            params['page']+=1
        incomplete=len(rows)>=1000
        cache={};results=[]
        if not rows:
            return [{'recherche':str(data),'statut':'AUCUNE LIGNE RNIC','code_insee':insee,
                     'commentaire':'Aucune copropriete retournee par l API pour la commune '+insee+'. Verifier le filtre et la publication RNIC.'}]
        for r in rows:
            addr=value(r,'adresse_reference','Adresse de reference','Adresse de référence','AdresseReference','Adresse')
            if not addr:continue
            if addr not in cache:cache[addr]=geo(addr)
            loc=cache[addr]
            if not loc or loc.get('longitude') in ('',None):continue
            d=distance(origin,(loc['longitude'],loc['latitude']))
            if self.rnic_radius.value() and d>self.rnic_radius.value():continue
            results.append({'recherche':str(data),'statut':'PROCHE - A VERIFIER','distance_m':d,'adresse':addr,'code_insee':insee,
                'matricule_rnic':value(r,'numero_immatriculation','Numero immatriculation','NumeroImmatriculation'),
                'nom_copropriete':value(r,'nom_usage_copropriete','Nom usage copropriete','Nom d usage de la copropriete'),
                'type_syndic':value(r,'type_syndic','Type de syndic','TypeSyndic'),
                'nom_entreprise':value(r,'identification_representant_legal','raison_sociale_representant_legal','Identification du representant legal','Raison sociale representant legal'),
                'siret':value(r,'siret_representant_legal','Siret representant legal','SiretRepresentantLegal'),
                'adresse_syndic':value(r,'adresse_representant_legal','adresse_syndic','Adresse representant legal','AdresseSyndic'),
                'source':'RNIC API tabulaire','commentaire':'Distance indicative; syndic non confirme pour la parcelle; RNIC API'+(' | Resultats limites a 1000 lignes' if incomplete else '')})
        results.sort(key=lambda r:r['distance_m'])
        return results or [{'recherche':str(data),'statut':'AUCUN CANDIDAT','commentaire':'Aucune copropriete dans le rayon parmi les lignes API consultees; resultat potentiellement incomplet'}]
    def one(self,idx,data):
        if idx==0:
            addr=data.get('adresse','');a=geo(addr)
            if not a:return [{'recherche':addr,'statut':'NON TROUVE'}]
            p=(a['longitude'],a['latitude']);radius=self.address_radius.value() if self.address_type.currentIndex()==0 else 0
            if radius:
                geom=QgsGeometry.fromPointXY(QgsPointXY(*p));to=QgsCoordinateTransform(QgsCoordinateReferenceSystem('EPSG:4326'),QgsCoordinateReferenceSystem('EPSG:2154'),QgsProject.instance());back=QgsCoordinateTransform(QgsCoordinateReferenceSystem('EPSG:2154'),QgsCoordinateReferenceSystem('EPSG:4326'),QgsProject.instance());geom.transform(to);geom=geom.buffer(radius,12);geom.transform(back)
            else:geom=QgsGeometry.fromPointXY(QgsPointXY(*p))
            fs=feat(CAD,{'geom':geom.asJson(),'source_ign':'PCI'})
            return [dict({'recherche':addr,'statut':'CANDIDATE' if radius else 'POINT','parcelle':ref(f),'commentaire':'Parcelle candidate, rattachement a verifier'},**a) for f in fs] or [dict({'recherche':addr,'statut':'ADRESSE TROUVEE'},**a)]
        if idx==1:
            fs=parcels(data['insee'],data.get('prefixe','000'),data['section'],data['numero'])
            if not fs:return [{'recherche':str(data),'statut':'PARCELLE NON TROUVEE'}]
            g=geometry(fs[0]['geometry']);p=g.pointOnSurface().asPoint();a=reverse((p.x(),p.y()))
            if not a:a=reverse((p.x(),p.y()),'municipality')
            return [dict({'recherche':str(data),'statut':'ADRESSE PROCHE' if a.get('adresse') else 'SANS ADRESSE','commentaire':'Adresse proche non certifiee'},**a)]
        if idx==2:
            p=self.coordinates(data);a=reverse(p);fs=feat(CAD,{'geom':json.dumps({'type':'Point','coordinates':list(p)}),'source_ign':'PCI'})
            if not a:a=reverse(p,'municipality')
            return [dict({'recherche':str(data),'statut':'OK','parcelle':', '.join(ref(f) for f in fs)},**a)]
        if idx in (3,5):
            q=data.get('siret') if idx==3 else data.get('recherche');found=api(ENT,{'q':q,'per_page':10}).get('results',[]);out=[]
            for e in found:
                siege=e.get('siege') or {};matching=e.get('matching_etablissements') or [];est=next((v for v in matching if str(v.get('siret'))==str(q)),siege)
                out.append({'recherche':q,'statut':'ENTREPRISE IDENTIFIEE','nom_entreprise':e.get('nom_complet',''),'siren':e.get('siren',''),'siret':est.get('siret',''),'adresse_syndic':est.get('adresse',''),'source':'Recherche Entreprises','commentaire':'E-mail et telephone non fournis par cette source'})
            if idx==5:
                try:
                    records=api(ADMIN,{'where':'search(nom,"'+str(q).replace('"','')+'")','limit':20}).get('results',[])
                    for e in records:
                        out.append({'recherche':q,'statut':'ORGANISME PUBLIC','nom_entreprise':e.get('nom',''),'siren':e.get('siren',''),'siret':e.get('siret',''),'email':e.get('adresse_courriel',''),'telephone':str(e.get('telephone') or ''),'source':'Annuaire administration'})
                except Exception as ex:out.append({'recherche':q,'statut':'SOURCE ADMIN INDISPONIBLE','commentaire':str(ex)})
            return out or [{'recherche':q,'statut':'NON TROUVE'}]
        return self.rnic(data)
    def search(self):
        self.clear();idx=self.tabs.currentIndex()
        try:
            if self.batch.isChecked():
                if not self.file:raise ValueError('Importer un fichier')
                _,raw=self.records(self.file)
                data=[{k:row.get(w.currentData(),'') if w.currentData() else '' for k,w in self.mapping.items()} for row in raw]
                if idx==2:
                    for row in data:row['epsg']=row.get('epsg') or self.batch_epsg.currentData()
            else:
                data=[{k:w.currentData() if isinstance(w,QComboBox) else w.text() for k,w in self.inputs[idx].items()}]
            useful=[r for r in data if any(str(v).strip() for k,v in r.items() if k not in ('prefixe','epsg'))]
            total=len(useful);count=0;errors=0;cancelled=False
            progress=QProgressDialog('Preparation des recherches...','Annuler',0,total,self)
            progress.setWindowTitle('AGIS | Traitement en masse' if self.batch.isChecked() else 'AGIS | Recherche')
            progress.setMinimumDuration(0 if self.batch.isChecked() else 1200)
            progress.setAutoClose(False);progress.setAutoReset(False)
            try:
                for row in useful:
                    QApplication.processEvents()
                    if progress.wasCanceled():cancelled=True;break
                    count+=1
                    progress.setLabelText('Recherche {} / {} | {} resultat(s) | {} erreur(s)'.format(count,total,len(self.rows),errors))
                    try:
                        for result in self.one(idx,row):self.add(result)
                    except Exception as ex:
                        errors+=1
                        message='Ligne {} : {}: {}'.format(count,type(ex).__name__,ex)
                        self.add({'recherche':str(row),'statut':'ERREUR SOURCE','commentaire':message})
                        self.diagnostics.setText(message);self.diagnostics.setVisible(True)
                    progress.setValue(count)
                    self.status.setText('{} / {} recherches | {} resultats | {} erreurs'.format(count,total,len(self.rows),errors))
                    QApplication.processEvents()
            finally:
                progress.close()
            self.status.setText('{} recherches, {} resultats, {} erreurs{}'.format(count,len(self.rows),errors,' | ANNULE' if cancelled else ''))
        except Exception as ex:self.error(ex)
    def export_geographic(self):
        if not self.rows:return self.error(ValueError('Aucun resultat a cartographier'))
        formats=['Couche temporaire QGIS','GeoPackage (.gpkg)','Shapefile (.shp)']
        choice,ok=QFileDialog.getSaveFileName(self,'Export geographique',
            'AGIS_resultats.gpkg','GeoPackage (*.gpkg);;Shapefile (*.shp)') if False else ('',False)
        from qgis.PyQt.QtWidgets import QInputDialog
        selected,ok=QInputDialog.getItem(self,'AGIS | Affichage cartographique',
            'Destination des resultats',formats,0,False)
        if not ok:return
        path=''
        if selected!=formats[0]:
            ext='gpkg' if selected==formats[1] else 'shp'
            path,_=QFileDialog.getSaveFileName(self,'Exporter la couche',
                'AGIS_resultats.'+ext,('GeoPackage (*.gpkg)' if ext=='gpkg' else 'Shapefile (*.shp)'))
            if not path:return
            if not path.lower().endswith('.'+ext):path+='.'+ext
        columns=self.selected_columns()
        layer=QgsVectorLayer('Point?crs=EPSG:4326','AGIS | Resultats geolocalises','memory')
        provider=layer.dataProvider()
        provider.addAttributes([QgsField(k,QVariant.String) for k in columns]);layer.updateFields()
        points=[];not_located=0;cache={}
        progress=QProgressDialog('Geolocalisation des resultats','Annuler',0,len(self.rows),self)
        progress.setMinimumDuration(0)
        try:
            for i,row in enumerate(self.rows):
                QApplication.processEvents()
                if progress.wasCanceled():break
                xy=None
                try:
                    lon=row.get('longitude');lat=row.get('latitude')
                    if lon not in ('',None) and lat not in ('',None):xy=(float(lon),float(lat))
                except (ValueError,TypeError):pass
                if xy is None:
                    address=str(row.get('adresse') or row.get('adresse_syndic') or '').strip()
                    if address:
                        if address not in cache:
                            try:
                                result=geo(address)
                                cache[address]=(float(result['longitude']),float(result['latitude'])) if result.get('longitude') not in ('',None) else None
                            except Exception:cache[address]=None
                        xy=cache[address]
                if xy and -180<=xy[0]<=180 and -90<=xy[1]<=90:
                    f=QgsFeature(layer.fields());f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(*xy)))
                    f.setAttributes([str(row.get(k,'') or '') for k in columns]);points.append(f)
                else:not_located+=1
                progress.setValue(i+1)
        finally:progress.close()
        if not points:
            return self.error(ValueError('Aucun point localisable. Verifiez les adresses et les coordonnees.'))
        provider.addFeatures(points);layer.updateExtents()
        if path:
            options=QgsVectorFileWriter.SaveVectorOptions()
            options.driverName='GPKG' if selected==formats[1] else 'ESRI Shapefile'
            options.fileEncoding='UTF-8'
            if selected==formats[1]:options.layerName='agis_resultats'
            result=QgsVectorFileWriter.writeAsVectorFormatV3(layer,path,
                QgsProject.instance().transformContext(),options)
            if result[0]!=QgsVectorFileWriter.NoError:
                return self.error(RuntimeError('Export geographique impossible : '+str(result)))
            loaded=QgsVectorLayer(path,'AGIS | Resultats exportes','ogr')
            if not loaded.isValid():return self.error(RuntimeError('Fichier exporte mais couche non lisible dans QGIS'))
            layer=loaded
        QgsProject.instance().addMapLayer(layer)
        if not layer.extent().isEmpty():
            self.iface.mapCanvas().setExtent(layer.extent());self.iface.mapCanvas().refresh()
        self.status.setText('{} points ajoutes a QGIS | {} sans localisation{}'.format(
            len(points),not_located,' | '+path if path else ''))
    def export(self,excel):
        if not self.rows:return self.error(ValueError('Aucun resultat'))
        columns=self.selected_columns()
        path,_=QFileDialog.getSaveFileName(self,'Exporter','AGIS_resultats'+('.xlsx' if excel else '.csv'),'Excel (*.xlsx)' if excel else 'CSV (*.csv)')
        if not path:return
        try:
            if excel:
                import openpyxl
                from openpyxl.styles import PatternFill,Font
                wb=openpyxl.Workbook();ws=wb.active;ws.append(columns)
                for c in ws[1]:c.fill=PatternFill('solid',fgColor='000091');c.font=Font(color='FFFFFF',bold=True)
                for row in self.rows:ws.append([str(row.get(k,'') or '') for k in columns])
                ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions;wb.save(path)
            else:
                with open(path,'w',encoding='utf-8-sig',newline='') as f:
                    wr=csv.DictWriter(f,fieldnames=columns,delimiter=';');wr.writeheader()
                    for row in self.rows:wr.writerow({k:row.get(k,'') for k in columns})
            self.status.setText('Export : '+path)
        except Exception as ex:self.error(ex)
class Plugin:
    def __init__(self,iface):self.iface=iface;self.action=None;self.dialog=None
    def initGui(self):
        from qgis.PyQt.QtGui import QIcon
        import os
        icon_path=os.path.join(os.path.dirname(__file__),'icon.png')
        self.action=QAction(QIcon(icon_path),'AGIS Foncier',self.iface.mainWindow())
        self.action.triggered.connect(self.run)
        self.iface.addPluginToMenu('AGIS Foncier',self.action);self.iface.addToolBarIcon(self.action)
    def unload(self):self.iface.removePluginMenu('AGIS Foncier',self.action);self.iface.removeToolBarIcon(self.action)
    def run(self):
        if self.dialog is None:self.dialog=Window(self.iface)
        self.dialog.show();self.dialog.raise_();self.dialog.activateWindow()
