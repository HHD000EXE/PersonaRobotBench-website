"""Export the composed Task 1 release scene to an embedded glTF 2.0 viewer model."""
import argparse
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
import re
import subprocess
from pathlib import Path
import struct
import fast_simplification
import numpy as np
from PIL import Image
import trimesh
from pxr import Usd, UsdGeom, UsdShade

ap=argparse.ArgumentParser()
ap.add_argument('source',type=Path)
ap.add_argument('output',type=Path)
ap.add_argument('--ffmpeg',default=os.environ.get('FFMPEG_EXE','ffmpeg'))
ap.add_argument('--source-repository', help='Repository owner/name. Defaults to this checkout’s GitHub origin.')
ap.add_argument('--source-revision', default='HEAD', help='Verify all exported sources against this Git commit.')
ap.add_argument('--supplement', action='append', default=[], metavar='OWNER/REPOSITORY@REVISION',
                help='Allow missing files from this exact Git commit, available in the same local object database.')
args=ap.parse_args()
source=args.source.resolve()
out=args.output.resolve()
out.parent.mkdir(exist_ok=True,parents=True)
entry='tasks/shared_desk/scenes/shared_desk_g1.usda'
stage=Usd.Stage.Open(str(source/entry))
cache=UsdGeom.XformCache()
yup=np.array([[1,0,0,0],[0,0,1,0],[0,-1,0,0],[0,0,0,1]])
gltf={'asset':{'version':'2.0','generator':'PersonaRobotBench release scene viewer export'},'scene':0,
      'scenes':[{'nodes':[]}],'nodes':[],'meshes':[],'materials':[],'textures':[],'images':[],
      'accessors':[],'bufferViews':[]}
data=bytearray()
def put(kind,item):
    gltf[kind].append(item)
    return len(gltf[kind])-1

def view(raw,target=None):
    data.extend(b'\0'*(-len(data)%4))
    desc={'buffer':0,'byteLength':len(raw),'byteOffset':len(data)}
    if target is not None:desc['target']=target
    data.extend(raw)
    return put('bufferViews',desc)

def accessor(a,indices=False):
    a=np.ascontiguousarray(a)
    dtype={np.dtype('float32'):5126,np.dtype('uint16'):5123,np.dtype('uint32'):5125}[a.dtype]
    return put('accessors',{'bufferView':view(a.tobytes(),34963 if indices else 34962),'componentType':dtype,'count':len(a),
      'type':'SCALAR' if a.ndim==1 else 'VEC'+str(a.shape[1]),'min':np.atleast_1d(a.min(0)).tolist(),'max':np.atleast_1d(a.max(0)).tolist()})

textures={}; materials={}; counts=Counter(); tex_hashes={}; mesh_triangles=0
def filehash(p):return sha256(p.read_bytes()).hexdigest()
def param(shader,names,default):
    if shader:
        for k in names:
            i=shader.GetInput(k)
            if i and not i.HasConnectedSource() and i.Get() is not None: return i.Get()
    return default

def image_path(shader,name):
    if not shader:return None
    i=shader.GetInput(name)
    if not i or not i.HasConnectedSource():return None
    con,channel,_=i.GetConnectedSource()
    node=UsdShade.Shader(con.GetPrim())
    f=node.GetInput('file')
    if not f or not f.Get():return None
    assert f.Get().resolvedPath, f.Get()
    return (Path(f.Get().resolvedPath),str(channel))

def texture(kind,paths):
    key=(kind,*paths)
    if key in textures:return textures[key]
    decoded=[]
    for pair in paths:
        if pair is None:
            decoded.append(None);continue
        path,channel=pair
        tex_hashes[path.relative_to(source).as_posix()]=filehash(path)
        if path.suffix.lower()=='.exr':
            # Preserve linear values in roughness, metallic and OpenGL normal maps.
            result=subprocess.run([args.ffmpeg,'-hide_banner','-loglevel','error','-threads','1','-apply_trc','linear',
                '-i',str(path),'-filter_threads','1','-frames:v','1','-pix_fmt','rgb24','-f','image2pipe','-vcodec','ppm','pipe:1'],
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True)
            if result.stderr.strip():
                raise ValueError(f"EXR decoding failed for {path.name}: {result.stderr.decode(errors='replace')}")
            decoded_source=BytesIO(result.stdout)
        else:decoded_source=path
        with Image.open(decoded_source) as im:
            im.thumbnail((768,768) if kind=='color' else (512,512),Image.Resampling.LANCZOS)
            decoded.append(im.copy())
    def band(im,channel):
        if channel in ('r','g','b','a') and channel.upper() in im.getbands():return im.getchannel(channel.upper())
        return im.convert('L')
    if kind=='color':
        rgb=decoded[0].convert('RGB') if decoded[0] is not None else Image.new('RGB',decoded[1].size,'white')
        if decoded[1] is not None:
            a=band(decoded[1],paths[1][1]).resize(rgb.size)
            if a.getextrema()[0]<255:rgb.putalpha(a)
        image=rgb
    elif kind=='normal':image=decoded[0].convert('RGB')
    else:
        size=next(im.size for im in decoded if im is not None)
        rough=band(decoded[0],paths[0][1]).resize(size) if decoded[0] else Image.new('L',size,255)
        metal=band(decoded[1],paths[1][1]).resize(size) if decoded[1] else Image.new('L',size,255)
        image=Image.merge('RGB',(Image.new('L',size,255),rough,metal))
    buf=BytesIO();fmt='PNG' if 'A' in image.getbands() else 'JPEG'
    image.save(buf,format=fmt,quality=85,subsampling=0,optimize=True)
    ti=put('images',{'bufferView':view(buf.getvalue()),'mimeType':'image/png' if fmt=='PNG' else 'image/jpeg'})
    textures[key]=put('textures',{'source':ti})
    return textures[key]

def material(v):
    m,_=UsdShade.MaterialBindingAPI(v).ComputeBoundMaterial()
    key=str(m.GetPath()) if m else 'USD fallback'
    if key in materials:return materials[key]
    sh=(m.ComputeSurfaceSource()[0] or m.ComputeSurfaceSource('mdl')[0]) if m else None
    color=list(param(sh,['diffuseColor','diffuse_color_constant'],(.5,.5,.5)))
    rough=float(param(sh,['roughness','reflection_roughness_constant'],.5))
    metal=float(param(sh,['metallic','metallic_constant'],0.))
    alpha=float(param(sh,['opacity','opacity_constant'],1.))
    diff=image_path(sh,'diffuseColor'); opacity=image_path(sh,'opacity')
    rough_path=image_path(sh,'roughness');metal_path=image_path(sh,'metallic')
    normal=image_path(sh,'normal')
    pbr={'baseColorFactor':[*(color if not diff else (1,1,1)),alpha],
         'roughnessFactor':1 if rough_path else rough,'metallicFactor':1 if metal_path else metal}
    body={'name':key,'pbrMetallicRoughness':pbr,'doubleSided':True}
    if diff or opacity:
        pbr['baseColorTexture']={'index':texture('color',(diff,opacity))}
    if alpha<1 or opacity:body['alphaMode']='BLEND'
    if rough_path or metal_path:
        pbr['metallicRoughnessTexture']={'index':texture('orm',(rough_path,metal_path))}
    if normal:body['normalTexture']={'index':texture('normal',(normal,))}
    em=list(param(sh,['emissiveColor'],(0,0,0)))
    if any(em):body['emissiveFactor']=np.clip(em,0,1).tolist()
    materials[key]=put('materials',body)
    return materials[key]

def corners(values,interp,indices,sizes):
    if values is None or len(values)==0:return None
    values=np.array(values,dtype='f4')
    if interp=='faceVarying':return values
    if interp in ('vertex','varying'):return values[indices]
    if interp=='uniform':return np.repeat(values,sizes,axis=0)
    if interp=='constant':return np.broadcast_to(values[0],(len(indices),values.shape[1]))
    raise ValueError(interp)

def recorded_geom(prim):
    m=UsdGeom.Mesh(prim)
    points=np.asarray(m.GetPointsAttr().Get(),dtype='f4')
    ids=np.asarray(m.GetFaceVertexIndicesAttr().Get(),dtype=np.int32)
    sizes=np.asarray(m.GetFaceVertexCountsAttr().Get(),dtype=np.int32)
    starts=np.cumsum(np.r_[0,sizes[:-1]])
    tris=[]; polys=[]
    for j in range(1,int(sizes.max())-1):
        enabled=np.flatnonzero(sizes>j+1)
        start=starts[enabled]
        tris.append(np.column_stack([start,start+j,start+j+1]))
        polys.append(enabled)
    tris=np.concatenate(tris);polys=np.concatenate(polys)
    if m.GetOrientationAttr().Get()=='leftHanded':tris=tris[:,::-1]
    robot=str(prim.GetPath()).startswith('/World/Robot/')
    if robot and len(tris)>3000:
        # Only untextured G1 body/hand parts use geometric decimation.
        # Vendor meshes use one position per face corner. Weld positions before
        # simplification so coincident edges survive as part of the same piece.
        _,source_idx,remap=np.unique(points.view(np.dtype((np.void,12))).ravel(),
                                        return_index=True,return_inverse=True)
        v,f=fast_simplification.simplify(points[source_idx].astype('f8'),remap[ids[tris]].astype('i4'),target_reduction=.8)
        mesh=trimesh.Trimesh(vertices=v,faces=f,process=False)
        return mesh.vertices.astype('f4'),mesh.vertex_normals.astype('f4'),None,mesh.faces,np.full(len(f),material(prim))
    uv=UsdGeom.PrimvarsAPI(prim).GetPrimvar('st')
    tc=corners(uv.ComputeFlattened(),uv.GetInterpolation(),ids,sizes) if uv and uv.HasValue() else None
    if tc is not None:tc=tc.copy();tc[:,1]=1.-tc[:,1]
    norm=corners(m.GetNormalsAttr().Get(),m.GetNormalsInterpolation(),ids,sizes)
    pos=points[ids]
    if norm is None:
        v=points[ids[tris]]
        facen=np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0])
        norm=np.zeros_like(pos)
        for j in range(3):np.add.at(norm,tris[:,j],facen)
    lens=np.linalg.norm(norm,axis=1);norm=norm.copy()
    norm[lens<1.e-9]=(0,0,1);norm/=np.maximum(np.linalg.norm(norm,axis=1,keepdims=True),1.e-9)
    merged=np.ascontiguousarray(np.column_stack((pos,norm,tc) if tc is not None else (pos,norm)),dtype='f4')
    _,unique,indices=np.unique(merged.view(np.dtype((np.void,4*merged.shape[1]))).ravel(),return_index=True,return_inverse=True)
    matids=np.full(len(sizes),-1,dtype=int)
    for subset in UsdShade.MaterialBindingAPI(prim).GetMaterialBindSubsets():
        subset_ids=np.asarray(subset.GetIndicesAttr().Get(),dtype=int)
        if len(subset_ids):matids[subset_ids]=material(subset.GetPrim())
    if (matids<0).any():matids[matids<0]=material(prim)
    return pos[unique],norm[unique],(tc[unique] if tc is not None else None),indices[tris],matids[polys]

for prim in Usd.PrimRange.Stage(stage,Usd.TraverseInstanceProxies()):
    if not prim.IsA(UsdGeom.Gprim):continue
    shape=UsdGeom.Imageable(prim);path=str(prim.GetPath())
    if shape.ComputeVisibility()=='invisible' or shape.ComputePurpose() in ('guide','proxy') or 'collision' in path.lower() or 'groundplane' in path.lower():continue
    if prim.GetTypeName()=='Mesh':
        pos,norm,uv,tri,matids=recorded_geom(prim)
    elif prim.GetTypeName()=='Cube':
        size=UsdGeom.Cube(prim).GetSizeAttr().Get()
        cube=trimesh.creation.box(extents=[size]*3)
        pos=np.array(cube.triangles.reshape(-1,3),dtype='f4')
        norm=np.repeat(np.array(cube.face_normals,dtype='f4'),3,axis=0);uv=None
        tri=np.arange(len(pos)).reshape(-1,3);matids=np.full(len(tri),material(prim))
    else:raise ValueError((prim.GetTypeName(),path))
    matrix=yup@np.array(cache.GetLocalToWorldTransform(prim)).T
    attrs={'POSITION':accessor(pos.astype('f4')),'NORMAL':accessor(norm.astype('f4'))}
    if uv is not None:attrs['TEXCOORD_0']=accessor(uv.astype('f4'))
    parts=[]
    for mi in sorted(set(matids)):
        inds=tri[matids==mi].ravel()
        parts.append({'attributes':attrs,'material':int(mi),'indices':accessor(inds.astype('u2' if len(pos)<=65535 else 'u4'),True),'mode':4})
    gi=put('meshes',{'name':path,'primitives':parts})
    ni=put('nodes',{'name':path,'mesh':gi,'matrix':matrix.T.ravel().tolist()})
    gltf['scenes'][0]['nodes'].append(ni)
    counts[prim.GetTypeName()]+=1;mesh_triangles+=len(tri)
data.extend(b'\0'*(-len(data)%4))
gltf['buffers']=[{'byteLength':len(data)}]
gltf['asset']['copyright']='Task 1 source asset credits and adaptation details in shared-desk.provenance.json'
js=json.dumps(gltf,separators=(',',':'),allow_nan=False).encode();js+=b' '*(-len(js)%4)
glb_bytes=(struct.pack('<III',0x46546c67,2,28+len(js)+len(data))+struct.pack('<I4s',len(js),b'JSON')+js+struct.pack('<I4s',len(data),b'BIN\x00')+data)
layers={}
for layer in stage.GetUsedLayers():
    p=Path(layer.realPath)
    if p.is_file() and p.is_relative_to(source):layers[p.relative_to(source).as_posix()]=filehash(p)
models=sorted({s.split('/')[2] for s in layers if s.startswith('home_backgrounds/models/')})
assets=json.loads((source/'tasks/shared_desk/config/visual_models.json').read_text())
credits=[{'asset':name,'source':f'https://polyhaven.com/a/{name}','license':'CC0 1.0'} for name in models]
for i in credits:
    a=next((x for x in assets.values() if x['model']==i['asset']),None)
    if a:i.update({k:v for k,v in a.items() if k in ['source','license','credit']})
def git(*args):
    return subprocess.check_output(['git','-C',str(source),*args])

def verified_tree(revision, paths):
    commit=git('rev-parse','--verify',revision+'^{commit}').decode().strip()
    tree=git('ls-tree','-r','-z',commit,'--',*paths)
    blobs={}
    for line in tree.split(b'\0'):
        if line:
            meta,path=line.split(b'\t',1)
            blobs[path.decode()]=meta.split()[-1].decode()
    return commit,blobs

def github_name(remote):
    # Only emit the repository slug. Credential-bearing or unrelated URLs
    # never enter the public output.
    match=re.search(r'github\.com[:/]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$',remote)
    if not match:raise ValueError('Please specify --source-repository OWNER/REPO.')
    return match[1]

repository=args.source_repository or github_name(git('remote','get-url','origin').decode().strip())
if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repository):
    raise ValueError('Invalid repository slug')
paths=sorted(set(layers)|set(tex_hashes))
commit,primary=verified_tree(args.source_revision,paths)
observed={p:git('hash-object','--',p).decode().strip() for p in paths}
unmatched={p for p in paths if observed[p]!=primary.get(p)}
additional=[]
for entry_spec in args.supplement:
    slug,rev=entry_spec.rsplit('@',1)
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',slug):raise ValueError('Invalid supplementary repository slug')
    if not unmatched:break
    supplement_commit,blobs=verified_tree(rev,sorted(unmatched))
    matched=sorted(p for p in unmatched if observed[p]==blobs.get(p))
    if matched:
        additional.append({'repository':slug,'revision':supplement_commit,'paths':matched})
        unmatched.difference_update(matched)
if unmatched:
    raise ValueError('Files differ from their declared Git revision(s): '+', '.join(sorted(unmatched)))
out.write_bytes(glb_bytes)
report={'sourceRepository':repository,'sourceRevision':commit,'entryLayer':entry,
    'role':'Static initial scene for web viewing. Unitree G1 and task objects retain the authored transforms.',
    'supplementarySources':additional,
    'conversions':['USD Z-up to glTF Y-up in meters.','Robot meshes larger than 3,000 triangles reduced by 80% for web display.','Material subsets, face-varying UVs, texture colors, normals, roughness and metallic channels mapped to glTF. Color textures downsampled to 768 px, auxiliary channels to 512 px.','Vendor MDL diffuse, metallic and roughness values mapped to glTF PBR. Physics, sensors and collision shapes excluded.'],
    'robotCredit':'Unitree G1 from NVIDIA Isaac Sim, Unitree Robotics BSD-3-Clause; bundled notice in ../vendor/LICENSE.unitree.',
    'modelCredits':credits,'ambientLighting':'Poly Haven residential_garden CC0.','geometryCounts':dict(counts),
    'sourceTextures':dict(sorted(tex_hashes.items())),'sourceLayers':[{'path':k,'sha256':layers[k]} for k in sorted(layers)],'triangles':mesh_triangles,'outputSha256':filehash(out),'bytes':out.stat().st_size}
report['textureCredits']=[
    {'asset':'wood_floor','source':'https://polyhaven.com/a/wood_floor','license':'CC0 1.0'},
    {'asset':'kitchen_wood','source':'https://polyhaven.com/a/kitchen_wood','license':'CC0 1.0'},
    {'asset':'wall plaster','source':'https://polyhaven.com/a/beige_wall_001','license':'CC0 1.0'},
    {'asset':'residential_garden','source':'https://polyhaven.com/a/residential_garden','license':'CC0 1.0'}]
out.with_suffix('.provenance.json').write_text(json.dumps(report,indent=2)+'\n')
print('Exported',out,counts,mesh_triangles,len(tex_hashes),'texture source files',out.stat().st_size)
