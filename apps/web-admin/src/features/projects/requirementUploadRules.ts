export const checkRequirementUploads = async (_: unknown, ids?: number[]) => {
  if (ids?.includes(0)) throw new Error("请完成上传或移除失败附件");
};
