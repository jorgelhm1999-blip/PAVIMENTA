"""Clean, numbered CAD views for vision; images remain in memory."""
import base64
from shapely import maximum_inscribed_circle
from shapely.geometry import Point

from PySide6.QtCore import Qt, QByteArray, QBuffer, QIODevice, QRectF, QPointF
from PySide6.QtGui import QImage, QPainter, QPainterPath, QColor, QPen, QFont

LINE_COLORS={"ACERA":"#9a681b","ISLETA":"#2369b3","MEDIANA":"#56822d",
             "APARCAMIENTO":"#8d40ac","CARRIL BICI":"#c44343","CONTORNO":"#1a8b6a","CIERRE":"#279caa"}


def render_view(analysis,bounds,target_ids,width=1600,height=1200):
    image=QImage(width,height,QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter=QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        xmin,ymin,xmax,ymax=bounds
        span_x,span_y=max(xmax-xmin,1e-6),max(ymax-ymin,1e-6)
        margin,top,bottom=45,95,60
        scale=min((width-2*margin)/span_x,(height-top-bottom)/span_y)
        offset_x=(width-span_x*scale)/2
        offset_y=top+(height-top-bottom-span_y*scale)/2

        def point(x,y):
            return QPointF(offset_x+(x-xmin)*scale,offset_y+(ymax-y)*scale)

        def path_of(rings):
            path=QPainterPath()
            path.setFillRule(Qt.FillRule.OddEvenFill)
            for ring in rings:
                coords=list(ring)
                path.moveTo(point(*coords[0][:2]))
                for coords2 in coords[1:]:
                    path.lineTo(point(*coords2[:2]))
            return path

        painter.setClipRect(QRectF(20,top-10,width-40,height-top-bottom+20))
        # Confirmed user corrections provide context. Unconfirmed guesses never
        # supply a fill color which could bias the model towards the old guess.
        for face in analysis.faces:
            if face.confirmed:
                path=path_of([face.geometry.exterior.coords]+[r.coords for r in face.geometry.interiors])
                painter.fillPath(path,QColor("#e9edf0"))
        for line in analysis.lines:
            color=LINE_COLORS.get(line.category,"#555555")
            pen=QPen(QColor(color),2)
            if line.category=="CIERRE":
                pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawPath(path_of([line.geometry.coords]))
        painter.setFont(QFont("Arial",12,QFont.Weight.Bold))
        for face in analysis.faces:
            if face.id not in target_ids and not face.confirmed:
                continue
            try:
                # Put the ID well inside its face. A generic representative
                # point can sit almost on the roundabout's inner curb and make
                # the road ID appear to belong to the sidewalk ring.
                circle=maximum_inscribed_circle(face.geometry,tolerance=max(1/scale,1e-7))
                p=Point(circle.coords[0])
            except Exception:
                p=face.geometry.representative_point()
            if not (xmin<=p.x<=xmax and ymin<=p.y<=ymax):
                continue
            label=str(face.id)+(f" [{face.material} CONF]" if face.confirmed else "")
            metrics=painter.fontMetrics()
            size=metrics.boundingRect(label)
            center=point(p.x,p.y)
            rect=QRectF(center.x()-size.width()/2-4,center.y()-size.height()/2-3,size.width()+8,size.height()+6)
            painter.fillRect(rect,QColor("#ffffff"))
            painter.setPen(QPen(QColor("#111111"),1))
            painter.drawText(rect,Qt.AlignmentFlag.AlignCenter,label)
        painter.setClipping(False)
        painter.setPen(QColor("#111111"))
        painter.setFont(QFont("Arial",14,QFont.Weight.Bold))
        painter.drawText(30,26,"PAVIMENTA · IDs de recintos · colores = CAPAS DE BORDE")
        painter.setFont(QFont("Arial",11))
        names={"APARCAMIENTO":"APARCAM_LIN","CARRIL BICI":"CARRIL BICI_LIN"}
        x,y=30,53
        for key,color in LINE_COLORS.items():
            label=names.get(key,key+"_LIN")
            painter.setPen(QPen(QColor(color),3))
            painter.drawLine(x,y-4,x+22,y-4)
            painter.setPen(QColor("#111111"))
            painter.drawText(x+28,y,label)
            x+=painter.fontMetrics().horizontalAdvance(label)+65
            if x>width-230:
                x,y=30,76
        painter.setFont(QFont("Arial",10))
        painter.drawText(30,height-22,"Objetivos: "+", ".join(str(i) for i in sorted(target_ids)))
    finally:
        painter.end()
    data=QByteArray()
    buffer=QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer,"PNG"):
        raise ValueError("No se pudo preparar la vista del plano para la IA.")
    return base64.b64encode(bytes(data)).decode("ascii")


def render_views(analysis,batch):
    all_bounds=[line.geometry.bounds for line in analysis.lines]
    overview=(min(b[0] for b in all_bounds),min(b[1] for b in all_bounds),
              max(b[2] for b in all_bounds),max(b[3] for b in all_bounds))
    boxes=[face.geometry.bounds for face in batch]
    detail=[min(b[0] for b in boxes),min(b[1] for b in boxes),max(b[2] for b in boxes),max(b[3] for b in boxes)]
    padding=max(detail[2]-detail[0],detail[3]-detail[1],1)*.15
    detail=(detail[0]-padding,detail[1]-padding,detail[2]+padding,detail[3]+padding)
    ids={face.id for face in batch}
    return [render_view(analysis,overview,ids),render_view(analysis,detail,ids)]
