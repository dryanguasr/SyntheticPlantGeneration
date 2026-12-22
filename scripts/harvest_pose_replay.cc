// Offscreen playback of recorded world-space link poses, not a Gazebo sensor.
// g++ -std=c++17 -O2 harvest_pose_replay.cc -o replay $(pkg-config --cflags --libs assimp opencv4 tinyxml2 egl gl eigen3 jsoncpp)
// ./replay config.json | ffmpeg -f rawvideo -pix_fmt bgr24 -s 1080x1920 -r 30 -i - -pix_fmt yuv420p clip.mp4
// Camera editing is independent of the simulation. A shot comprises {from,to,
// frames,start,end}, where a camera is [look_x,look_y,look_z,az_deg,el_deg,
// distance_metres,vertical_fov_deg]. Input units are SI, Z up.
#define GL_GLEXT_PROTOTYPES
#include <GL/gl.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <Eigen/Geometry>
#include <assimp/Importer.hpp>
#include <assimp/postprocess.h>
#include <assimp/scene.h>
#include <json/json.h>
#include <opencv2/imgcodecs.hpp>
#include <opencv2/imgproc.hpp>
#include <tinyxml2.h>
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace fs = std::filesystem;
using namespace Eigen;
using V = Vector3f;
using M = Matrix4f;
using Pose = Isometry3f;
using X = tinyxml2::XMLElement;
using std::string;
using std::runtime_error;
constexpr float rad = M_PI / 180;

Json::Value load(const fs::path &path) {
    std::ifstream file(path);
    Json::Value value;
    if (!file || !(file >> value)) throw runtime_error("Cannot read " + path.string());
    return value;
}

void startGL() {
    EGLint major, minor;
    auto display = eglGetDisplay(EGL_DEFAULT_DISPLAY);
    if (!eglInitialize(display,&major,&minor)) {
        display = eglGetPlatformDisplay(EGL_PLATFORM_SURFACELESS_MESA, EGL_DEFAULT_DISPLAY, nullptr);
        if (!eglInitialize(display,&major,&minor)) throw runtime_error("EGL unavailable");
    }
    if (!eglBindAPI(EGL_OPENGL_API)) throw runtime_error("OpenGL API unavailable");
    EGLConfig config;
    EGLint count;
    const EGLint attrs[] = {EGL_SURFACE_TYPE,EGL_PBUFFER_BIT,EGL_RENDERABLE_TYPE,EGL_OPENGL_BIT,EGL_NONE};
    if (!eglChooseConfig(display,attrs,&config,1,&count) || !count) throw runtime_error("EGL config unavailable");
    const EGLint dimensions[] = {EGL_WIDTH,1,EGL_HEIGHT,1,EGL_NONE};
    auto buffer = eglCreatePbufferSurface(display,config,dimensions);
    const EGLint version[] = {EGL_CONTEXT_MAJOR_VERSION,3,EGL_CONTEXT_MINOR_VERSION,3,EGL_NONE};
    auto context = eglCreateContext(display,config,EGL_NO_CONTEXT,version);
    if (!eglMakeCurrent(display,buffer,buffer,context)) throw runtime_error("Missing EGL context");
    std::cerr << glGetString(GL_RENDERER) << "  " << glGetString(GL_VERSION) << "\n";
    glEnable(GL_DEPTH_TEST);
    glPixelStorei(GL_PACK_ALIGNMENT,1);
    glPixelStorei(GL_UNPACK_ALIGNMENT,1);
}

GLuint shader(GLenum type, const char *source) {
    auto id = glCreateShader(type);
    glShaderSource(id,1,&source,nullptr);
    glCompileShader(id);
    GLint ok;
    glGetShaderiv(id,GL_COMPILE_STATUS,&ok);
    if (!ok) {
        char msg[3000];
        glGetShaderInfoLog(id,sizeof(msg),nullptr,msg);
        throw runtime_error(msg);
    }
    return id;
}

GLuint program(const char *vs,const char *fs) {
    auto id = glCreateProgram();
    glAttachShader(id,shader(GL_VERTEX_SHADER,vs));
    glAttachShader(id,shader(GL_FRAGMENT_SHADER,fs));
    glLinkProgram(id);
    GLint ok;
    glGetProgramiv(id,GL_LINK_STATUS,&ok);
    if (!ok) throw runtime_error("Shader link failed");
    return id;
}

const char *shadowVertex = R"glsl(#version 330
layout(location=0) in vec3 p;
uniform mat4 view, model;
void main() { gl_Position=view * model * vec4(p,1); }
)glsl";

const char *vertex = R"glsl(#version 330
layout(location=0) in vec3 p;
layout(location=1) in vec3 n;
layout(location=2) in vec2 uv;
uniform mat4 view,model,light;
out vec3 world,normal,proj;
out vec2 tex;
void main() {
    vec4 pt=model*vec4(p,1);
    world=pt.xyz;
    normal=mat3(model)*n;
    tex=uv;
    proj=(light*pt).xyz*.5+.5;
    gl_Position=view*pt;
}
)glsl";

const char *fragment = R"glsl(#version 330
in vec3 world,normal,proj;
in vec2 tex;
uniform vec3 eye,albedo,base,focus,sun;
uniform int kind;
uniform sampler2DShadow depthMap;
uniform sampler2D atlas;
out vec4 rgb;
float shadow() {
    if (min(proj.x,proj.y)<0.0 || max(proj.x,proj.y)>1.0) return 1.;
    float offset=0.8/float(textureSize(depthMap,0).x);
    float depth=proj.z-0.00025;
    return 0.25*(texture(depthMap,vec3(proj.xy+vec2(-offset,-offset),depth))
                +texture(depthMap,vec3(proj.xy+vec2(-offset, offset),depth))
                +texture(depthMap,vec3(proj.xy+vec2( offset,-offset),depth))
                +texture(depthMap,vec3(proj.xy+vec2( offset, offset),depth)));
}
float grid(float period) {
    vec2 v=world.xy/period;
    vec2 d=abs(fract(v+.5)-.5)/max(fwidth(v),vec2(.00001));
    return 1.-smoothstep(0.,1.4,min(d.x,d.y));
}
void main() {
    vec3 v=normalize(eye-world);
    vec3 N=normalize(normal);
    if (dot(v,N)<0.) N=-N;
    float k=max(dot(N,sun),0.);
    float visibility=shadow();
    vec3 result;
    if(kind==1) {
        vec2 offset=world.xy-focus.xy;
        float falloff=exp(-.35*dot(offset,offset));
        vec3 floorColor=mix(vec3(.078,.112,.137),vec3(.215,.294,.317),falloff);
        floorColor+=vec3(.033,.047,.05)*(grid(.10)*.34 + grid(.5)*.58);
        float ambient=.40*exp(-7.*dot(world.xy-base.xy,world.xy-base.xy))+
                      .24*exp(-9.*dot(world.xy,world.xy));
        result=mix(vec3(.078,.112,.137),floorColor*(1.-ambient)*(.56+.44*visibility),
                   1.-smoothstep(4.,14.,length(offset)));
    } else {
        vec3 pigment=albedo;
        if(kind>=2) {
            vec4 map=texture(atlas,tex);
            pigment=mix(pigment,map.rgb,.84);
            if(kind==2) pigment=mix(pigment,vec3(.55,.69,.34),pow(map.a,.5)*.62);
            else pigment=mix(pigment,vec3(.14,.073,.042),map.a*.67);
        }
        vec3 key=vec3(1.08,1.,.91)*k*visibility;
        vec3 sky=mix(vec3(.23,.24,.22),vec3(.50,.59,.70),N.z*.5+.5);
        vec3 fill=vec3(.13,.15,.18)*max(dot(N,normalize(vec3(.4,-.8,.6))),0.);
        float edge=pow(1.-clamp(dot(N,v),0.,1.),3.);
        float spec=pow(max(dot(normalize(v+sun),N),0.),kind==0?38.:14.);
        float occlusion=1.-.35*exp(-12.*max(world.z,0.));
        vec3 light=sky+key+fill+vec3(.21,.19,.16)*max(dot(v,N),0.);
        if(kind>=2) light+=.27*max(-dot(N,sun),0.)*visibility;
        vec3 rim=vec3(.115,.151,.21)*pow(max(dot(normalize(vec3(-1.,.7,.3)),N),0.),3.);
        result=sqrt(max(vec3(.0),pigment*pigment*light+
                    (rim+.008+.17*visibility*spec+.123*edge)*(kind==0?1.:.18)))*occlusion;
        vec3 highlight=max(result-.82,vec3(0));
        result=min(result,vec3(.82))+.18*highlight/(highlight+.18);
    }
    rgb=vec4(result,1);
}
)glsl";

struct Vertex {
    V p,n;
    Vector2f uv=Vector2f::Zero();
};
struct Visual {
    std::string link;
    Pose local;
    V color;
    GLuint vao;
    int count,kind;
    GLuint atlas;
};

struct Batch { GLuint vao; int count; };
Batch upload(const std::vector<Vertex> &v) {
    if (v.empty()) throw runtime_error("Empty mesh");
    GLuint vao, buffer;
    glGenVertexArrays(1,&vao);
    glBindVertexArray(vao);
    glGenBuffers(1,&buffer);
    glBindBuffer(GL_ARRAY_BUFFER,buffer);
    glBufferData(GL_ARRAY_BUFFER,sizeof(Vertex)*v.size(),v.data(),GL_STATIC_DRAW);
    for (int i=0;i<3;++i) {
        glEnableVertexAttribArray(i);
        glVertexAttribPointer(i,i==2?2:3,GL_FLOAT,GL_FALSE,sizeof(Vertex),
                              reinterpret_cast<void *>(3*i*sizeof(float)));
    }
    return {vao,static_cast<int>(v.size())};
}

Batch fromObj(const fs::path &path) {
    Assimp::Importer importer;
    importer.SetPropertyFloat(AI_CONFIG_PP_GSN_MAX_SMOOTHING_ANGLE,32);
    const auto *scene=importer.ReadFile(path.string(),aiProcess_Triangulate|
        aiProcess_JoinIdenticalVertices|aiProcess_GenSmoothNormals|aiProcess_PreTransformVertices);
    if (!scene) throw runtime_error(path.string()+": "+importer.GetErrorString());
    std::vector<Vertex> vertices;
    for (unsigned int i=0;i<scene->mNumMeshes;++i) {
        auto &mesh=*scene->mMeshes[i];
        if (!mesh.HasNormals()) throw runtime_error("No mesh normals");
        for (unsigned int j=0;j<mesh.mNumFaces;++j) {
            if (mesh.mFaces[j].mNumIndices!=3) throw runtime_error("Non-triangle");
            for (int k=0;k<3;++k) {
                auto index=mesh.mFaces[j].mIndices[k];
                auto p=mesh.mVertices[index], n=mesh.mNormals[index];
                Vertex v{{p.x,p.y,p.z},{n.x,n.y,n.z}};
                if (mesh.HasTextureCoords(0)) {
                    auto uv=mesh.mTextureCoords[0][index];
                    v.uv={uv.x,uv.y};
                }
                vertices.push_back(v);
            }
        }
    }
    return upload(vertices);
}

Batch box(const V &size) {
    std::vector<Vertex> verts;
    for(int i=0;i<3;i++) for (int sign : {-1,1}) {
        V n=sign*V::Unit(i);
        for (int j : {0,1,2,2,3,0}) {
            V p=n;
            p[(i+1)%3]=(j==0||j==3)?-1:1;
            p[(i+2)%3]=(j<2)?-1:1;
            verts.push_back({p.cwiseProduct(size)*.5f,n});
        }
    }
    return upload(verts);
}

Batch cylinder(float radius,float length) {
    std::vector<Vertex> verts;
    for(int j=0;j<48;++j) {
        float a=j*M_PI/24,b=(j+1)*M_PI/24;
        V u(cos(a),sin(a),0),v(cos(b),sin(b),0),h(0,0,.5f*length);
        for (int sign:{-1,1}) {
            V n=sign*V::UnitZ();
            verts.insert(verts.end(),{{sign*h,n},{sign*h+radius*u,n},{sign*h+radius*v,n}});
        }
        Vertex A{radius*u-h,u}, B{radius*v-h,v}, C{radius*v+h,v}, D{radius*u+h,u};
        verts.insert(verts.end(),{A,B,C,A,C,D});
    }
    return upload(verts);
}

GLuint texture(const fs::path &base, const string &preset) {
    auto image=cv::imread((base/(preset+"_albedo.png")).string());
    auto veins=cv::imread((base/(preset+"_vein_mask.png")).string(),cv::IMREAD_GRAYSCALE);
    if (image.empty() || veins.empty()) throw runtime_error("Missing texture maps "+preset);
    std::vector<cv::Mat> channels;
    cv::split(image,channels);
    channels.push_back(veins);
    cv::merge(channels,image);
    cv::flip(image,image,0);
    GLuint id;
    glGenTextures(1,&id);
    glBindTexture(GL_TEXTURE_2D,id);
    glTexImage2D(GL_TEXTURE_2D,0,GL_RGBA8,image.cols,image.rows,0,GL_BGRA,GL_UNSIGNED_BYTE,image.data);
    glGenerateMipmap(GL_TEXTURE_2D);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_LINEAR_MIPMAP_LINEAR);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_T,GL_CLAMP_TO_EDGE);
    return id;
}

V vector3(const char *str) {
    V p;
    if (!str || !(std::istringstream(str)>>p[0]>>p[1]>>p[2])) throw runtime_error("Bad xyz");
    return p;
}
const char *body(X *node,const char *name) {
    if (node->FirstChildElement(name)) return node->FirstChildElement(name)->GetText();
    return nullptr;
}
Pose relative(X *element) {
    Pose t=Pose::Identity();
    if (auto xyzrpy=body(element,"pose")) {
        auto pt=element->FirstChildElement("pose");
        if (pt->Attribute("relative_to")) throw runtime_error("Unsupported relative_to");
        float x,y,z,r,p,w;
        if (sscanf(xyzrpy,"%f %f %f %f %f %f",&x,&y,&z,&r,&p,&w)!=6) throw runtime_error("Expected xyz rpy");
        t.translate(V(x,y,z)).rotate(AngleAxisf(w,V::UnitZ()))
            .rotate(AngleAxisf(p,V::UnitY())).rotate(AngleAxisf(r,V::UnitX()));
    }
    return t;
}

struct Scene {
    std::vector<Visual> parts;
    std::map<fs::path,Batch> meshes;
    std::map<string,GLuint> maps;
    fs::path textures;

    void add(const fs::path &file) {
        tinyxml2::XMLDocument doc;
        if (doc.LoadFile(file.c_str())!=tinyxml2::XML_SUCCESS) throw runtime_error("Unreadable "+file.string());
        auto world=doc.RootElement()->FirstChildElement("world");
        if (!world) throw runtime_error("Expected a harvest world");
        for (auto root=world->FirstChildElement("model");root;root=root->NextSiblingElement("model")) {
            string model=root->Attribute("name");
            if (model=="ground") continue;
            if (model=="harvester") addModel(file,root,"robot");
            else if (model=="harvested") addModel(file,root,"fruit");
            else if (model.find("uchuva_")==0) addModel(file,root,"plant");
            else throw runtime_error("Unrecognized model "+model);
        }
        for (auto name:{"plant","fruit","base_link","gripper_right_jaw","gripper_left_jaw"})
            if (std::none_of(parts.begin(),parts.end(),[name](const auto &v){return v.link==name;}))
                throw runtime_error(string("Missing visual for ")+name);
    }
    void addModel(const fs::path &file,X *root,const string &role) {
        for (auto link=root->FirstChildElement("link");link;link=link->NextSiblingElement("link")) {
            string name=role=="robot"?link->Attribute("name"):role;
            // Dynamic link poses already include their model transform.
            Pose frame=role=="plant"?relative(root)*relative(link):Pose::Identity();
            for (auto v=link->FirstChildElement("visual");v;v=v->NextSiblingElement("visual")) {
                auto geometry=v->FirstChildElement("geometry");
                auto material=v->FirstChildElement("material");
                if(!geometry||!material) throw runtime_error("Incomplete SDF visual");
                V color=vector3(body(material,"diffuse"));
                Batch batch;
                string preset;
                if (auto mesh=geometry->FirstChildElement("mesh")) {
                    if (body(mesh,"scale") && !vector3(body(mesh,"scale")).isApprox(V::Ones()))
                        throw runtime_error("Unsupported mesh scale");
                    string uri=body(mesh,"uri");
                    if (uri.find("file://")==0) uri.erase(0,7);
                    auto path=file.parent_path()/uri;
                    if (!meshes.count(path)) meshes[path]=fromObj(path);
                    batch=meshes.at(path);
                    string n=v->Attribute("name");
                    if(n=="foliage") preset="leaf_healthy";
                    if(n.find("inflated_green")!=string::npos) preset="calyx_green_v0";
                    if(n.find("transitioning_yellow")!=string::npos) preset="calyx_transition_v0";
                    if(n.find("straw_yellow")!=string::npos) preset="calyx_straw_v0";
                    if(n.find("dry_deteriorated")!=string::npos) preset="calyx_dry_v0";
                } else if (auto shape=geometry->FirstChildElement("box")) {
                    batch=box(vector3(body(shape,"size")));
                } else if (auto shape=geometry->FirstChildElement("cylinder")) {
                    batch=cylinder(std::stof(body(shape,"radius")),std::stof(body(shape,"length")));
                } else throw runtime_error("Unsupported visual geometry");
                if (!preset.empty()&&!maps.count(preset)) maps[preset]=texture(textures,preset);
                parts.push_back({name,frame*relative(v),color,batch.vao,batch.count,
                                preset.empty()?0:preset=="leaf_healthy"?2:3,maps[preset]});
            }
        }
    }
};

Pose readPose(const Json::Value &v) {
    if (v.size()!=7) throw runtime_error("Expected x,y,z,qx,qy,qz,qw");
    for (const auto &x:v) if (!x.isNumeric()||!std::isfinite(x.asDouble())) throw runtime_error("Invalid coordinate");
    Quaternionf q(v[6].asFloat(),v[3].asFloat(),v[4].asFloat(),v[5].asFloat());
    if(std::abs(q.norm()-1.f)>.001f) throw runtime_error("Invalid orientation");
    Pose t=Pose::Identity();
    t.translate(V(v[0].asFloat(),v[1].asFloat(),v[2].asFloat())).rotate(q.normalized());
    return t;
}

using Poses=std::map<string,Pose>;
Poses sample(const Json::Value &frames,float time) {
    int i=0,last=int(frames.size())-1;
    while(i<last && frames[i+1]["time_s"].asFloat()<time) ++i;
    auto &a=frames[i],&b=frames[std::min(last,i+1)];
    float t=a["time_s"].asFloat(), s=b["time_s"].asFloat();
    if(time<t-.0001f || time>s+.0001f) throw runtime_error("Outside telemetry");
    float u=s==t?0.f:std::clamp((time-t)/(s-t),0.f,1.f);
    Poses result;
    auto interpolate=[&](const string &key,const Json::Value &first,const Json::Value &second,float fraction) {
        Pose start=readPose(first),end=readPose(second);
        auto rot=Quaternionf(start.rotation()).slerp(fraction,Quaternionf(end.rotation()));
        result.emplace(key,Translation3f((1-fraction)*start.translation()+fraction*end.translation())*rot);
    };
    for (const auto &key:a["links"].getMemberNames())
        interpolate(key,a["links"][key],b["links"][key],u);
    // The closest fruit sample can have been paired with several joint rows.
    // Interpolate using the timestamps at which Gazebo observed the fruit.
    auto fruitTime=[&](int j){return frames[j].get("fruit_time_s",frames[j]["time_s"]).asFloat();};
    while (i>0 && fruitTime(i)>time) --i;
    while (i<last && fruitTime(i+1)<=time) ++i;
    int next=std::min(i+1,last);
    float span=fruitTime(next)-fruitTime(i);
    float f=span>0?std::clamp((time-fruitTime(i))/span,0.f,1.f):0.f;
    interpolate("fruit",frames[i]["fruit_pose"],frames[next]["fruit_pose"],f);
    result.emplace("plant",Pose::Identity());
    return result;
}

M lookAt(V eye,V center) {
    V z=(eye-center).normalized(),x=V::UnitZ().cross(z).normalized(),y=z.cross(x);
    M out=M::Identity();
    out.block<3,3>(0,0)<<x.transpose(),y.transpose(),z.transpose();
    out.block<3,1>(0,3)=-out.block<3,3>(0,0)*eye;
    return out;
}

void verifyBuffer() {
    if(glCheckFramebufferStatus(GL_FRAMEBUFFER)!=GL_FRAMEBUFFER_COMPLETE)
        throw runtime_error("Missing framebuffer");
}

struct Render {
    int width,height,res;
    GLuint fbo,output,sunBuffer,depthMap,shader,depthShader;
    V sun=V(-.5f,-.8f,1.45f).normalized(),focus{0,0,0.45};
    Render(int w,int h,int samples,int size) : width(w),height(h),res(size) {
        shader=program(vertex,fragment);
        depthShader=program(shadowVertex,"#version 330\nvoid main(){}");
        glGenFramebuffers(1,&fbo);
        glGenFramebuffers(1,&output);
        for (auto id:{fbo,output}) {
            glBindFramebuffer(GL_FRAMEBUFFER,id);
            for (auto slot:{GL_COLOR_ATTACHMENT0,GL_DEPTH_ATTACHMENT}) {
                GLuint rb;
                glGenRenderbuffers(1,&rb);
                glBindRenderbuffer(GL_RENDERBUFFER,rb);
                auto format=slot==GL_DEPTH_ATTACHMENT?GL_DEPTH_COMPONENT24:GL_RGBA8;
                glRenderbufferStorageMultisample(GL_RENDERBUFFER,id==fbo?samples:0,format,w,h);
                glFramebufferRenderbuffer(GL_FRAMEBUFFER,slot,GL_RENDERBUFFER,rb);
            }
            verifyBuffer();
        }
        glGenFramebuffers(1,&sunBuffer);
        glBindFramebuffer(GL_FRAMEBUFFER,sunBuffer);
        glGenTextures(1,&depthMap);
        glBindTexture(GL_TEXTURE_2D,depthMap);
        glTexImage2D(GL_TEXTURE_2D,0,GL_DEPTH_COMPONENT24,res,res,0,GL_DEPTH_COMPONENT,GL_FLOAT,nullptr);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_COMPARE_MODE,GL_COMPARE_REF_TO_TEXTURE);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_LINEAR);
        glFramebufferTexture2D(GL_FRAMEBUFFER,GL_DEPTH_ATTACHMENT,GL_TEXTURE_2D,depthMap,0);
        glDrawBuffer(GL_NONE);
        glReadBuffer(GL_NONE);
        verifyBuffer();
    }
    void render(const Scene &scene,const Poses &poses,const std::array<float,7> &c) const {
        V aim(c[0],c[1],c[2]);
        float a=rad*c[3],e=rad*c[4],f=1.f/tan(rad*.5f*c[6]);
        V eye=aim+c[5]*V(cos(a)*cos(e),sin(a)*cos(e),sin(e));
        M proj=M::Zero();
        proj(0,0)=f*height/width;
        proj(1,1)=f;
        proj(2,2)=-1.0001f;
        proj(2,3)=-.020001f;
        proj(3,2)=-1;
        M view=proj*lookAt(eye,aim);
        M light=M::Identity();
        light(0,0)=light(1,1)=.58f;
        light(2,2)=-.25f;
        light(2,3)=-1.f;
        light*=lookAt(focus+4*sun,focus);
        for(bool depth:{true,false}) {
            auto pass=depth?depthShader:shader;
            glBindFramebuffer(GL_FRAMEBUFFER,depth?sunBuffer:fbo);
            glViewport(0,0,depth?res:width,depth?res:height);
            glClearColor(.078,.112,.137,1.);
            glClear(GL_COLOR_BUFFER_BIT|GL_DEPTH_BUFFER_BIT);
            glUseProgram(pass);
            auto unif=[&](const char *name){return glGetUniformLocation(pass,name);};
            glUniformMatrix4fv(unif("view"),1,GL_FALSE,(depth?light:view).data());
            if(depth) {
                glEnable(GL_POLYGON_OFFSET_FILL);
                glPolygonOffset(1.5f,2.f);
            } else {
                glDisable(GL_POLYGON_OFFSET_FILL);
                glUniformMatrix4fv(unif("light"),1,GL_FALSE,light.data());
                glUniform3fv(unif("sun"),1,sun.data());
                glUniform3fv(unif("eye"),1,eye.data());
                glUniform3fv(unif("focus"),1,focus.data());
                glUniform3fv(unif("base"),1,poses.at("base_link").translation().data());
                glActiveTexture(GL_TEXTURE0);
                glBindTexture(GL_TEXTURE_2D,depthMap);
                glUniform1i(unif("depthMap"),0);
                glActiveTexture(GL_TEXTURE1);
                glUniform1i(unif("atlas"),1);
            }
            auto model=unif("model"),color=unif("albedo"),kind=unif("kind");
            for(auto &part:scene.parts) {
                if(depth && part.kind==1) continue;
                if(!poses.count(part.link)) throw runtime_error("Missing pose "+part.link);
                Pose matrix=poses.at(part.link)*part.local;
                glUniformMatrix4fv(model,1,GL_FALSE,matrix.data());
                if(!depth) {
                    glUniform3fv(color,1,part.color.data());
                    glUniform1i(kind,part.kind);
                    if(part.atlas) glBindTexture(GL_TEXTURE_2D,part.atlas);
                }
                glBindVertexArray(part.vao);
                glDrawArrays(GL_TRIANGLES,0,part.count);
            }
        }
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER,output);
        glBlitFramebuffer(0,0,width,height,0,height,width,0,GL_COLOR_BUFFER_BIT,GL_NEAREST);
        glBindFramebuffer(GL_READ_FRAMEBUFFER,output);
        cv::Mat out(height,width,CV_8UC3);
        glReadPixels(0,0,width,height,GL_BGR,GL_UNSIGNED_BYTE,out.data);
        if (glGetError()!=GL_NO_ERROR) throw runtime_error("GL readback failed");
        if(fwrite(out.data,out.elemSize(),out.total(),stdout)!=out.total()) throw runtime_error("Output stream closed");
    }
};

int main(int argc,char **argv) try {
    if (argc!=2) throw runtime_error("Expected a replay configuration");
    auto cfg=load(argv[1]);
    auto data=load(cfg["poses"].asString());
    bool preview=cfg.get("preview_only",false).asBool();
    if (!preview && data["source"]!="native_joint_fk_and_nearest_fruit")
        throw runtime_error("Use recorded native poses, or explicitly set preview_only for planned poses");
    if (data["seed"]!=cfg["seed"] || data["parameter_preset"]!=cfg["parameter_preset"])
        throw runtime_error("Different plant seed or preset");
    const auto &frames=data["frames"];
    if(!frames.isArray()||frames.empty()) throw runtime_error("Missing simulation frames");
    for (int i=0;i<int(frames.size());i++) {
        if(!frames[i]["time_s"].isNumeric()|| (i && frames[i]["time_s"].asDouble()<=frames[i-1]["time_s"].asDouble()))
            throw runtime_error("Timestamps must increase");
        if (!preview && (!frames[i]["fruit_time_s"].isNumeric() ||
                (i && frames[i]["fruit_time_s"].asDouble()<frames[i-1]["fruit_time_s"].asDouble())))
            throw runtime_error("Missing or out-of-order fruit observations");
    }
    startGL();
    Scene scene;
    scene.textures=cfg["textures"].asString();
    scene.add(cfg["world"].asString());
    Batch ground=box({100.f,100.f,.1f});
    scene.parts.push_back({"plant",Pose(Translation3f(0,0,-.05f)),V::Ones(),ground.vao,ground.count,1,0});
    Render renderer(cfg["width"].asInt(),cfg["height"].asInt(),cfg.get("samples",4).asInt(),cfg.get("resolution",2048).asInt());
    if(cfg.isMember("focus")) renderer.focus=vector3(cfg["focus"].asCString());
    if(cfg.isMember("sun")) renderer.sun=vector3(cfg["sun"].asCString()).normalized();
    std::cerr<<frames.size()<<" poses; "<<scene.parts.size()<<" visuals including ground\n";
    if(cfg["shots"].empty()) throw runtime_error("Empty camera sequence");
    for (auto &shot:cfg["shots"]) {
        int n=shot["frames"].asInt();
        float from=shot["from"].asFloat(),to=shot["to"].asFloat();
        auto a=shot["start"],b=shot.get("end",a);
        if(a.size()!=7||b.size()!=7||n<=0||to<from) throw runtime_error("Invalid camera shot");
        for (auto &cam:{a,b}) {
            for (auto &value:cam)
                if (!value.isNumeric() || !std::isfinite(value.asDouble())) throw runtime_error("Invalid camera parameter");
            if(std::abs(cam[4].asFloat())>=90 || cam[5].asFloat()<=0 || cam[6].asFloat()<=0 || cam[6].asFloat()>=180)
                throw runtime_error("Invalid elevation, distance or field of view");
        }
        for(int i=0;i<n;++i) {
            float u=float(i)/std::max(1,n-1);
            std::array<float,7> c;
            for(int j=0;j<7;++j) c[j]=a[j].asFloat()*(1-u)+b[j].asFloat()*u;
            renderer.render(scene,sample(frames,from+(to-from)*u),c);
        }
        std::cerr<<"shot "<<from<<"–"<<to<<" s, "<<n<<" frames\n";
    }
    return 0;
} catch (const std::exception &e) {
    std::cerr << "Replay failed: " << e.what() << "\n";
    return 1;
}
